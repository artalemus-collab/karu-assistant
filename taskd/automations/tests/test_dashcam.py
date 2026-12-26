"""The dashboard camera modes (auto / on / off), manual holds, force, blocked permission and the reload handshake,
through the REAL camctl.js (in JavaScriptCore), the REAL taskd-api routers and the REAL engine + morning_greeting.py.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_dashcam
"""
import sys
from datetime import timedelta
from automations.tests.fakes import World

FILE, ID = "morning_greeting.py", "morning_greeting"
NOREFRESH = {"CAMERA_REFRESH_SECONDS = 300": "CAMERA_REFRESH_SECONDS = 86400"}
failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")
def logs_with(w, text): return [l for l in w.logs(ID) if text in l]
def push_camera(w, **p):
    """An automation-style camera request straight to taskd-api (as ctx.dashboard.camera does)."""
    if "until" in p: p["until"] = (w.now.replace(second=0) + timedelta(minutes=p.pop("until"))).isoformat()
    r = w.http.post("/dash/push", json={"type": "camera", "payload": {"reason": "test", **p}}); assert r.status_code == 200, r.text
def state(w): return w.http.get("/dash/state").json()

scenario("a reload during the window resumes the camera at once")
w = World(FILE, start="07:29", replace=NOREFRESH)
w.run_until("08:00")
check("watching before the reload", w.dash.on and w.dash.label() == "auto: watching until 11:00", w.dash.label())
w.dash.load()                                        # no engine step, no new event: the page resumes by itself
check("on again straight after the reload", w.dash.on and w.dash.label() == "auto: watching until 11:00", w.dash.label())
check("the server saw 'reload' and then 'schedule'", state(w)["camera"]["reason"] == "schedule" and state(w)["camera"]["mode"] == "auto", state(w)["camera"])
check("the engine didn't need to send anything", w.camera() == ["on 11:00"], w.camera())
w.cleanup()
w = World(FILE, start="06:00", replace=NOREFRESH)
push_camera(w, on=True, until=30)
import inbox
with inbox._lock: inbox._events.clear()              # the event is gone: only camera_wanted in the poll reply is left
w.dash.poll()
check("every inbox poll applies the current request (even without its event)", w.dash.on, w.dash.label())
w.cleanup()

scenario("a manual tap in auto mode is a 15-minute hold")
w = World(FILE, start="06:00", replace=NOREFRESH)     # before the window: only our own requests
push_camera(w, on=True, until=120); w.dash.poll()
w.dash.tap()
check("tap: off, chip shows the hold", not w.dash.on and w.dash.label() == "manual hold, auto resumes in 15 min", w.dash.label())
check("the hold reaches the server", state(w)["camera"]["hold"] == {"on": False, "remaining_s": 900} and state(w)["camera"]["reason"] == "manual", state(w)["camera"])
check("tracks stopped", w.dash.tracks_stopped())
w.step(600)
check("10 minutes later: still held, 5 min left", not w.dash.on and w.dash.label() == "manual hold, auto resumes in 5 min", w.dash.label())
w.step(300)
check("after 15 minutes auto resumes: on again", w.dash.on and w.dash.label().startswith("auto: watching"), w.dash.label())
w.dash.tap(); w.step(60); push_camera(w, on=True, until=60); w.dash.poll()
check("the next automation request ends a hold early", w.dash.on and w.dash.view()["hold"] is None, w.dash.view())
w.dash.tap(); w.dash.load()
check("a hold doesn't survive a reload", w.dash.on and w.dash.view()["hold"] is None, w.dash.view())
w.dash.tap(); w.dash.tap()
check("tapping back to what auto wants just ends the hold", w.dash.on and w.dash.view()["hold"] is None)
push_camera(w, on=False); w.dash.poll(); w.dash.tap()
check("tap while auto says off: a 15-min 'on' hold", w.dash.on and w.dash.view()["hold"]["on"] is True and w.dash.label() == "manual hold, auto resumes in 15 min", w.dash.label())
w.cleanup()

scenario("force beats a hold but never mode off")
w = World(FILE, start="06:00", replace=NOREFRESH)
push_camera(w, on=True, until=120); w.dash.poll(); w.dash.tap()
check("held off", not w.dash.on)
push_camera(w, on=True, until=120, force=True); w.dash.poll()
check("force request: on, hold gone", w.dash.on and w.dash.view()["hold"] is None)
w.dash.set_mode("off"); w.step(5)
check("mode off: camera off, chip 'off (manual)'", not w.dash.on and w.dash.label() == "off (manual)" and w.dash.tracks_stopped(), w.dash.label())
push_camera(w, on=True, until=120, force=True); w.dash.poll(); w.step(60)
check("force request in mode off: still off", not w.dash.on, w.dash.label())
check("the server learns why: mode off", state(w)["camera"]["reason"] == "mode off" and state(w)["camera"]["mode"] == "off", state(w)["camera"])
w.dash.tap()
check("chip in mode off flips to mode on", w.dash.ev("DC.mode") == "on" and w.dash.on and w.dash.ev("LS.camMode") == "on")
w.cleanup()

scenario("mode on ignores off requests")
w = World(FILE, start="06:00", replace=NOREFRESH, mode="on")
w.step()
check("mode on: watching without any request", w.dash.on and w.dash.label() == "on (manual)", w.dash.label())
push_camera(w, on=False); w.dash.poll(); push_camera(w, on=False, force=True); w.dash.poll(); w.step()
check("off requests (even forced) ignored", w.dash.on, w.dash.label())
check("reported as 'mode on'", state(w)["camera"]["reason"] == "mode on" and state(w)["camera"]["mode"] == "on", state(w)["camera"])
w.cleanup()
for old, new in (("managed", "auto"), ("always", "on"), ("off", "off")):
    w = World(FILE, start="06:00", replace=NOREFRESH, mode=old)
    check(f"old stored mode '{old}' reads as '{new}'", w.dash.ev("DC.mode") == new)
    w.cleanup()
w = World(FILE, start="06:00", replace=NOREFRESH)
check("?cam= values: auto/on/off/managed accepted, junk refused", w.dash.ev("['auto','on','off','managed','x'].map(m=>DC.setMode(m))") == [True, True, True, True, False] and w.dash.ev("DC.mode") == "auto")
w.cleanup()

scenario("blocked permission")
w = World(FILE, start="07:29", replace=NOREFRESH)
w.dash.blocked = True
w.run_until("07:32")
check("chip: 'blocked: allow the camera in the browser'", w.dash.label() == "blocked: allow the camera in the browser" and w.dash.view()["blocked"], w.dash.label())
check("the server knows: reason blocked", state(w)["camera"]["reason"] == "blocked")
w.run_until("07:45")
check("one clear log line and one toast, no silent retries by the automation", len(logs_with(w, "the browser blocks the camera")) == 1 and w.toasts() == ["camera blocked: allow it in the browser"] and w.camera() == ["on 11:00"], (w.toasts(), w.camera()))
w.dash.blocked = False; w.step(); w.step()
check("allowed: the page starts the camera by itself, chip back to watching", w.dash.on and w.dash.label() == "auto: watching until 11:00", w.dash.label())
w.cleanup()
w = World(FILE, start="07:29", replace=NOREFRESH, mode="off")
w.run_until("07:45")
check("mode off during the window: one log line + one toast 'camera mode is off'", len(logs_with(w, "camera mode is Off")) == 1 and w.toasts() == ["camera mode is off"] and not w.dash.on, (w.toasts(), w.logs(ID)))
w.dash.set_mode("auto"); w.step()
check("switched to auto: watching", w.dash.on)
w.cleanup()

scenario("an old page is told to reload")
w = World(FILE, start="06:00", replace=NOREFRESH, page_version="0ld0ld0ld0ld")
check("old page: chip says 'reload needed'", w.dash.view()["reloadNeeded"] and w.dash.label().startswith("reload needed · "), w.dash.label())
check("the server knows too", state(w)["page"]["reload_needed"] is True and state(w)["camera"]["page"] == "0ld0ld0ld0ld", state(w)["page"])
w.engine_step(); w.http.post("/automations/report", json={"status": w.engine.status(), "log": []})
check("the status view warns", any("out of date" in x for x in w.http.get("/automations/status").json()["warnings"]))
w.dash.load(version=inbox.page_version())
check("after reloading the current page: no warning", not w.dash.view()["reloadNeeded"] and not w.dash.label().startswith("reload needed"), w.dash.label())
w.cleanup()

scenario("the 07:30 flow, end to end")
w = World(FILE, start="07:00", replace=NOREFRESH)
w.step()
check("07:00 chip: 'auto: idle'", w.dash.label() == "auto: idle", w.dash.label())
w.run_until("07:31")
check("07:30: forced start, chip 'auto: watching until 11:00'", w.dash.on and w.dash.label() == "auto: watching until 11:00" and [p for t, p in w.pushed if t == "camera"][0].get("force") is True, w.dash.label())
w.run_until("08:12"); w.walk_past()
check("08:12 greeting", w.said() == ["Good morning, Alex!"] and w.heard() == ["Good morning, Alex!"])
check("camera off, chip 'auto: idle, next 07:30'", not w.dash.on and w.dash.label() == "auto: idle, next 07:30" and w.dash.tracks_stopped(), w.dash.label())
w.dash.load(); w.restart_api(); w.step(); w.start_engine(); w.run_until("10:59")
check("after greeting the camera is never re-enabled (reload, taskd-api and engine restarts)", w.camera() == ["on 11:00", "off"] and not w.dash.on, w.camera())
w.run_until("11:05"); w.next_day("07:29"); w.run_until("07:31")
check("next day 07:30: watching again", w.dash.on and w.camera()[-1] == "on 11:00", w.camera())
w.cleanup()
w = World(FILE, start="07:29", replace=NOREFRESH)
w.run_until("07:40"); w.dash.tap(); w.run_until("07:41")
check("hold beaten by the forced 07:30-style request? (RESPECT_MANUAL_OFF keeps it off)", not w.dash.on and logs_with(w, "switched off by hand"), w.logs(ID))
w.cleanup()
w = World(FILE, start="07:29", replace={**NOREFRESH, "RESPECT_MANUAL_OFF = True": "RESPECT_MANUAL_OFF = False"})
w.run_until("07:40"); w.dash.tap(); w.step()
check("RESPECT_MANUAL_OFF = False: the forced request beats the hold", w.dash.on and w.dash.view()["hold"] is None)
w.cleanup()

scenario("the safety refresh (CAMERA_REFRESH_SECONDS = 300)")
w = World(FILE, start="07:29")
w.run_until("07:56")
n = w.camera().count("on 11:00")
check("re-sent about every 5 minutes while watching", 5 <= n <= 7, n)
check("the refresh never leaves the chip anything but 'watching'", w.dash.label() == "auto: watching until 11:00", w.dash.label())
w.walk_past(); w.run_until("08:30")
check("no refresh after the greeting", w.camera()[-1] == "off" and w.camera().count("on 11:00") == n, w.camera())
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
