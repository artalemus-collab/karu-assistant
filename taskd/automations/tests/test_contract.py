"""Contract test: what automation files and the README call on ctx really exists on the REAL ctx, passes the
loader's safety guard, and works through the real HTTP client and taskd-api routers. Also: the engine notices
when its own code changed after it started (hot reload covers automation files only).

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_contract
"""
import os, re, sys, glob, tempfile
from datetime import datetime, timedelta
from automations.tests.fakes import World, FOLDER
from automations.engine import load_file, safety_problem, Engine, Store, code_hash
from automations.ctx import Ctx, TZ
import automations.cli as cli

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

# ---- 1. every ctx.<...>( call in the automation files, the template and the README exists on the real Ctx
sources = {os.path.basename(p): open(p, encoding="utf-8").read() for p in glob.glob(os.path.join(FOLDER, "*.py"))
           if os.path.basename(p) not in ("engine.py", "ctx.py", "cli.py", "__init__.py")}
sources["README.md"] = open(os.path.join(FOLDER, "README.md"), encoding="utf-8").read()
w = World("morning_greeting.py", start="08:00")
a = next(iter(w.engine.autos.values()))
ctx = Ctx(w.engine, a, {"actions": [], "logs": [], "ok": True, "manual": False, "counted": False, "seq": 0})
def resolve(chain):
    obj = ctx
    for part in chain.split("."):
        if part.startswith("_") or not hasattr(obj, part): return False
        obj = getattr(obj, part)
    return callable(obj)
for name, src in sorted(sources.items()):
    calls = sorted(set(re.findall(r"\bctx((?:\.[a-z_]+)+)\(", src)))
    missing = [c for c in calls if not resolve(c.lstrip("."))]
    check(f"{name}: all {len(calls)} ctx calls exist on the real ctx", not missing and calls, missing)
check("ctx.dashboard.camera_wanted is a real method (the 11:07 AttributeError was a stale engine)", resolve("dashboard.camera_wanted"))

# ---- 2. no guard or proxy hides public ctx functions; they work through the real client + taskd-api
probe = '''
from automations import on_demand
META = {"id": "probe", "name": "Probe"}
@on_demand
def go(ctx):
    ctx.state["wanted"] = ctx.dashboard.camera_wanted()
    ctx.state["actual"] = ctx.dashboard.camera_state()
    ctx.state["connected"] = ctx.dashboard.connected()
    ctx.state["cam"] = ctx.dashboard.camera(True, until="11:00", force=True)
    ctx.state["wanted2"] = ctx.dashboard.camera_wanted()
    ctx.state["home"] = ctx.people.home()
    ctx.state["all"] = ctx.people.all()
    ctx.state["is_home"] = ctx.people.is_home("alex")
    ctx.state["weather"] = ctx.weather_summary()
    ctx.state["toast"] = ctx.toast("probe")
    ctx.state["say"] = ctx.say("probe")
    ctx.state["wake"] = ctx.dashboard.wake()
    ctx.state["play"] = ctx.music.play("jazz")
    ctx.state["is_playing_after_play"] = ctx.music.is_playing()
    ctx.state["volume"] = ctx.music.volume(35)
    ctx.state["stop"] = ctx.music.stop()
    ctx.state["is_playing_after_stop"] = ctx.music.is_playing()
    ctx.state["youtube"] = ctx.dashboard.play_youtube(video_id="rFZHOHl-L8A")
    ctx.state["youtube_state"] = ctx.dashboard.youtube_state()
    ctx.state["play_choice"] = ctx.music.play_choice()
    ctx.state["play_choice_missing"] = ctx.music.play_choice("no-such-key")
    ctx.state["notify"] = ctx.notify("Alex", "probe")
    ctx.state["notify_tag"] = ctx.notify("Alex", "probe with tag", tag="probe-tag")
    ctx.state["once"] = [ctx.once_per_day("k"), ctx.once_per_day("k")]
    ctx.state["recently_seen_before"] = ctx.faces.recently_seen("Alex", 5)
    ctx.state["now"] = ctx.now().isoformat()
    ctx.state["quiet"] = ctx.quiet_hours()
    ctx.step("probing"); ctx.waiting("for nothing"); ctx.waiting(None); ctx.log("probe ok")
'''
d = tempfile.mkdtemp(prefix="probe-"); open(os.path.join(d, "probe.py"), "w").write(probe)
pa = load_file(os.path.join(d, "probe.py"))
check("a file using every public ctx function passes the loader guard", pa.error is None, pa.error)
w2 = World("probe.py", folder=d, start="08:00"); w2.step()
w2.media["probe"] = {"source": "youtube", "video_id": "dQw4w9WgXcQ", "playlist_id": None, "title": "Test choice"}
w2.engine.command({"cmd": "run_now", "id": "probe"})
st = w2.state("probe"); run = w2.engine.store.logs(1, "probe")[0]
check("probe ran without errors", run["ok"] and run["error"] is None and "probe ok" in run["logs"], run["error"])
check("camera_wanted() before/after a request (through /dash/state)", st["wanted"].get("on") is False and st["wanted2"].get("on") is True and st["wanted2"]["until"].endswith("T11:00:00+04:00") and st["wanted2"]["force"] is True and st["wanted2"]["req"], (st["wanted"], st["wanted2"]))
check("camera_state() returns what the dashboard reported, incl. mode and hold", st["actual"].get("reason") in ("reload", "schedule") and st["actual"].get("mode") == "auto" and "hold" in st["actual"] and "age_s" in st["actual"], st["actual"])
check("connected() true while the dashboard polls", st["connected"] is True)
check("camera request accepted (dashboard connected)", st["cam"] is True)
w2.step(); check("...and the dashboard obeyed: camera on", w2.dash.on)
check("people.home/all/is_home via /automations/people", st["home"] == ["Alex"] and st["all"][0]["name"] == "Alex" and st["is_home"] is True, (st["home"], st["all"]))
check("weather_summary via /dash/weather", st["weather"].startswith("It's 14 degrees"), st["weather"])
w2.step(); seen = w2.dash.ev("SEEN")
check("toast/say/wake reached the real dashboard page", st["toast"] and st["say"] and st["wake"] and ["say", {"text": "probe"}] in seen and ["toast", {"text": "probe"}] in seen, seen)
check("music via /music/cmd", st["play"] and st["stop"] and w2.music == [("play", "jazz"), ("volume", ""), ("pause", "")], w2.music)
check("music.volume via /music/cmd (value) -> /music/state", st["volume"] and w2.music_volume == 35, w2.music_volume)
check("music.is_playing via /music/state", st["is_playing_after_play"] is True and st["is_playing_after_stop"] is False,
      (st["is_playing_after_play"], st["is_playing_after_stop"]))
check("dashboard.play_youtube and music.play_choice via the real inbox 'youtube' push",
      st["youtube"] is True and w2.youtube() == [{"cmd": "stop"}, {"cmd": "play", "video_id": "rFZHOHl-L8A", "playlist_id": None},
                                                  {"cmd": "play", "video_id": "dQw4w9WgXcQ", "playlist_id": None}], w2.youtube())
check("music.play_choice() plays a saved YouTube choice, defaulting key to the automation's own id", st["play_choice"] is True, st["play_choice"])
check("music.play_choice() with no saved choice returns False", st["play_choice_missing"] is False, st["play_choice_missing"])
check("dashboard.youtube_state via /dash/state is {} before the dashboard ever reports one", st["youtube_state"] == {}, st["youtube_state"])
check("notify via /automations/notify -> Alex's phone service (Home Assistant faked)", st["notify"] is True and w2.notes[0] == ("mobile_app_alex_phone", "probe", None), w2.notes)
check("notify's tag reaches Home Assistant's data.tag (a later notify with the same tag replaces the last one)", st["notify_tag"] is True and w2.notes[1] == ("mobile_app_alex_phone", "probe with tag", "probe-tag"), w2.notes)
check("once_per_day, now in Baku, quiet hours", st["once"] == [True, False] and st["now"].endswith("+04:00") and st["quiet"] is False, (st["once"], st["now"]))
check("faces.recently_seen is False before any face event", st["recently_seen_before"] is False, st["recently_seen_before"])
w2.engine.fire_face("Alex Smith", 0.9)   # a full name: recently_seen (and @on_face) match by first name
w2.engine.command({"cmd": "run_now", "id": "probe"})
st3 = w2.state("probe")
check("faces.recently_seen is True right after fire_face, matched by first name", st3["recently_seen_before"] is True, st3["recently_seen_before"])
w2.now += timedelta(minutes=10)
w2.engine.command({"cmd": "run_now", "id": "probe"})
st4 = w2.state("probe")
check("faces.recently_seen is False again once past the requested window", st4["recently_seen_before"] is False, st4["recently_seen_before"])
w2.http.post("/dash/event", json={"type": "youtube_state", "playing": True, "video_id": "rFZHOHl-L8A", "title": "Test"})
w2.engine.command({"cmd": "run_now", "id": "probe"})
st2 = w2.state("probe")
check("dashboard.youtube_state reflects what the dashboard reports", st2["youtube_state"].get("playing") is True and
      st2["youtube_state"].get("video_id") == "rFZHOHl-L8A" and "age_s" in st2["youtube_state"], st2["youtube_state"])
for src, bad in [("ctx._client.push('say', {})", "._client"), ("ctx.dashboard._c._engine", "._c")]:
    p = os.path.join(d, "bad.py"); open(p, "w").write(f"from automations import on_demand\nMETA = {{'id': 'bad', 'name': 'B'}}\n@on_demand\ndef go(ctx): {src}\n")
    e = load_file(p).error or ""
    check(f"internals stay blocked: {src}", e.startswith("Not allowed") and "is internal" in e, e)
w.cleanup(); w2.cleanup()

# ---- 3. the engine notices its own code changed after it started
e = Engine(FOLDER, Store(":memory:"), client=w.client, out=lambda s: None, threaded=False)
check("engine records its code hash at start", e.code_hash == code_hash() and len(e.code_hash) == 12)
e.code_now = "0" * 12
st = e.status()
check("changed code -> status warning + restart_needed", st["engine"]["restart_needed"] and any("restart needed" in x for x in st["warnings"]), st["warnings"])
msgs = []
e = Engine(FOLDER, Store(":memory:"), client=w.client, out=msgs.append, threaded=False)
e.code_hash = "0" * 12                       # as if ctx.py changed after this engine started
e._due["scan"] = 0; e.step()
check("changed code, no self-restart: first scan only warns", not e.exit_requested and any("restart needed" in m for m in msgs), msgs)
e._due["scan"] = 0; e.step()
check("changed code, no self-restart (tests, cli): engine keeps running", not e.exit_requested)
e.self_restart = True
e._due["scan"] = 0; e.step()
check("changed code that imports cleanly + self-restart: engine exits so systemd starts the new code", e.exit_requested, msgs[-3:])
e2 = Engine(FOLDER, Store(":memory:"), client=w.client, out=msgs.append, threaded=False)
e2.self_restart, e2.code_hash, e2.code_now = True, "0" * 12, code_hash()
e2.running = {"x": {}}
e2._due["scan"] = 0; e2.step()
check("never exits while a handler is running", not e2.exit_requested)
e2.running, e2._code_checked = {}, (code_hash(), False)
e2._due["scan"] = 0; e2.step()
check("new code that fails to import: keeps the old engine running", not e2.exit_requested)
s = Store(":memory:")
now = datetime.now(TZ).isoformat(timespec="seconds")
s.kv_set("_engine", "status", {"now": now, "engine": {"code_hash": "0" * 12, "started": "2026-10-16T10:40:49+04:00"}})
note = cli.restart_note(s)
check("cli: 'restart needed' when the files changed after the engine started", note and note.startswith("RESTART NEEDED") and "10:40" in note, note)
s.kv_set("_engine", "status", {"now": now, "engine": {"code_hash": code_hash(), "started": now}})
check("cli: no warning when up to date", cli.restart_note(s) is None)
s.kv_set("_engine", "status", {"now": now, "engine": {"pid": 1}})
check("cli: an engine from before the check counts as needing a restart", (cli.restart_note(s) or "").startswith("RESTART NEEDED"))
old = (datetime.now(TZ) - timedelta(minutes=5)).isoformat(timespec="seconds")
s.kv_set("_engine", "status", {"now": old, "engine": {"code_hash": code_hash()}})
check("cli: engine not reporting", "isn't running" in (cli.restart_note(s) or ""))

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
