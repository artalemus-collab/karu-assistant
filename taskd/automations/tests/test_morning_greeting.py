"""Fake-clock tests for automations/morning_greeting.py, through the REAL engine, ctx, HTTP client and taskd-api
routers (see fakes.py). Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_morning_greeting
"""
import sys
from automations.tests.fakes import World

FILE, ID = "morning_greeting.py", "morning_greeting"
failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")
def logs_with(w, text): return [l for l in w.logs(ID) if text in l]
# The 5-minute safety refresh (CAMERA_REFRESH_SECONDS) is switched off here so request counts stay exact;
# "the safety refresh" scenario below tests it on its own.
NOREFRESH = {"CAMERA_REFRESH_SECONDS = 300": "CAMERA_REFRESH_SECONDS = 86400"}
def W(**kw):
    r = dict(NOREFRESH); r.update(kw.pop("replace", {})); return World(FILE, replace=r, **kw)

# 2026-10-16 is a Friday, 2026-10-17 a Saturday. The dashboard is in camera mode "auto" unless said otherwise.

scenario("a normal morning")
w = W(start="07:00")
w.run_until("07:29")
check("nothing before 07:30", w.pushed == [] and not w.dash.on, w.pushed)
w.run_until("07:31")
check("07:30: camera requested until 11:00 and the dashboard camera is on", w.camera() == ["on 11:00"] and w.dash.on, (w.camera(), w.dash.on))
st = w.status(ID)
check("status: waiting for the first motion", st["state"] == "waiting" and st["waiting_for"] == "Waiting for the first motion until 11:00", st["waiting_for"])
w.run_until("08:12")
check("no extra camera requests while all is well", w.camera() == ["on 11:00"], w.camera())
check("motion reaches the server", w.walk_past())
check("first motion: wake + greeting with the name", w.woke() == 1 and w.said() == ["Good morning, Alex!"], (w.woke(), w.said()))
check("the dashboard received the greeting", w.heard() == ["Good morning, Alex!"])
check("camera off after greeting", w.camera() == ["on 11:00", "off"] and not w.dash.on, (w.camera(), w.dash.on))
check("logged: motion received + greeted", logs_with(w, "motion received at 08:12:00 (level 9, 2 s): greeted") and logs_with(w, "greeted at 08:12: Good morning, Alex!"), w.logs(ID))
st = w.status(ID)
check("status armed; next run is the 11:00 end of window", st["state"] == "armed" and st["next_run_local"] == "today at 11:00", (st["state"], st["next_run_local"]))
w.run_until("11:05")
check("after 11:00 the next run is tomorrow 07:30", w.status(ID)["next_run_local"] == "tomorrow at 07:30")
check("11:00: nothing more sent", w.camera() == ["on 11:00", "off"] and len(w.said()) == 1, w.camera())
w.next_day("07:29"); w.run_until("07:31")
check("next day starts again", w.camera() == ["on 11:00", "off", "on 11:00"] and w.dash.on, w.camera())
check("no errors", w.errors() == [], w.errors())
w.cleanup()

scenario("WARMUP_SECONDS: motion right after the camera starts is ignored (start-up flicker, auto-exposure)")
w = W(start="07:29", replace={"WARMUP_SECONDS = 30": "WARMUP_SECONDS = 20"})
w.run_until("07:30"); w.step(1); check("camera on", w.dash.on)
w.walk_past()
check("motion right after camera-on: ignored, logged", w.said() == [] and logs_with(w, "camera just started: ignored for 20 s while it settles"), w.logs(ID))
w.step(21); w.walk_past()
check("motion once past WARMUP_SECONDS: greets normally", w.said() == ["Good morning, Alex!"], w.said())
w.cleanup()

scenario("motion inside the window greets once; outside is ignored (and logged)")
w = W(start="07:29")
w.run_until("08:00"); w.walk_past()
w.dash.tap()                                        # camera back on by hand to see more motion
w.step(15); w.walk_past(); w.run_until("09:30"); w.walk_past()
check("only one greeting, one wake", w.said() == ["Good morning, Alex!"] and w.woke() == 1, w.said())
check("later motion logged as already greeted", logs_with(w, "already greeted today at 08:00"), w.logs(ID))
w.cleanup()
w = W(start="06:00", mode="always")      # camera always on, so motion arrives outside the window
w.step(); w.walk_past(); w.at("11:30"); w.step(); w.walk_past()
check("motion outside the window: no greeting, no camera request", w.said() == [] and w.camera() == [], (w.said(), w.camera()))
check("...but each is logged with the reason", len(logs_with(w, "outside the window (07:30-11:00)")) == 2, w.logs(ID))
w.next_day("07:40"); w.step(); w.step(31); w.walk_past()   # the late start re-arms WARMUP_SECONDS from "now": clear it first
check("inside the window it greets", w.said() == ["Good morning, Alex!"], w.said())
w.cleanup()

scenario("camera turned off by a page reload")
w = W(start="07:29")
w.run_until("08:00")
w.dash.load()                                       # page reloaded: camera off (reason reload), then it re-syncs
check("after the reload the dashboard turned itself back on (taskd-api remembered)", w.dash.on)
w.step()
check("no needless extra request", w.camera() == ["on 11:00"], w.camera())
w.restart_api(); w.dash.load(); w.step(); w.step()  # reload while taskd-api had forgotten the request
check("reload + forgotten request: the engine asks again and the camera comes on", w.dash.on and w.camera() == ["on 11:00", "on 11:00"], (w.dash.on, w.camera()))
check("logged with the reason", logs_with(w, "camera was off at 08:0"), w.logs(ID))
w.walk_past(); check("then greets", w.said() == ["Good morning, Alex!"])
w.cleanup()

scenario("camera switched off by hand, RESPECT_MANUAL_OFF = True")
w = W(start="07:29")
w.run_until("07:40"); w.dash.tap()
check("tap: the camera is off", not w.dash.on)
w.run_until("08:30")
check("left off: one 'off' so it stays off after the 15-min hold, then nothing for 50 minutes", w.camera() == ["on 11:00", "off"] and not w.dash.on, w.camera())
check("logged once", len(logs_with(w, "camera switched off by hand at 07:40: leaving it off until 11:00")) == 1, w.logs(ID))
check("status explains it", "switched off by hand" in w.status(ID)["waiting_for"], w.status(ID)["waiting_for"])
check("walking past isn't seen", w.walk_past() is False and w.said() == [])
w.dash.tap(); w.step()
check("tap again: on, logged, waiting again", w.dash.on and logs_with(w, "camera switched back on by hand at 08:30: watching again") and w.status(ID)["waiting_for"] == "Waiting for the first motion until 11:00", w.logs(ID))
w.step(31); w.walk_past(); check("then greets", w.said() == ["Good morning, Alex!"])   # past WARMUP_SECONDS after the tap-back-on re-armed it
w.cleanup()
w = W(start="07:29")
w.run_until("07:40"); w.dash.tap(); w.run_until("11:01")
check("left off all morning (past the 15-min hold): off at 11:00, window over logged", w.camera() == ["on 11:00", "off", "off"] and not w.dash.on and logs_with(w, "nobody was greeted today"), w.camera())
w.cleanup()

scenario("camera switched off by hand, RESPECT_MANUAL_OFF = False")
w = W(start="07:29", replace={"RESPECT_MANUAL_OFF = True": "RESPECT_MANUAL_OFF = False"})
w.run_until("07:40"); w.dash.tap(); w.step()
cams = [p for t, p in w.pushed if t == "camera"]
check("turned back on (force clears the manual override)", w.dash.on and cams[-1].get("force") is True, w.camera())
check("logged", logs_with(w, "turning it back on (RESPECT_MANUAL_OFF = False)"), w.logs(ID))
w.dash.tap(); w.step(5)                             # off by hand again, 5 s after the last request
check("at most one request per 20 s", len(w.camera()) == 2 and not w.dash.on, w.camera())
w.step(30); check("...then asks again at the next 30 s check", len(w.camera()) == 3 and w.dash.on, w.camera())
w.cleanup()

scenario("camera blocked by the browser")
w = W(start="07:29")
w.dash.blocked = True
w.run_until("07:35")
check("blocked: one toast", w.toasts() == ["camera blocked: allow it in the browser"], w.toasts())
n = len(w.camera())
check("the automation doesn't retry silently (one request)", n == 1, n)
check("logged once, with a clear line", len(logs_with(w, "the browser blocks the camera")) == 1, w.logs(ID))
check("the page itself retries every 30 s and its chip says so", 9 <= w.dash.ev("GUM") <= 11 and w.dash.label() == "blocked: allow the camera in the browser", (w.dash.ev("GUM"), w.dash.label()))
w.run_until("07:40")
check("still one toast after 10 minutes", w.toasts() == ["camera blocked: allow it in the browser"])
w.dash.blocked = False; w.run_until("07:42")
check("allowed: camera on, logged", w.dash.on and logs_with(w, "camera is on again"), (w.dash.on, w.logs(ID)))
w.walk_past(); check("then greets", w.said() == ["Good morning, Alex!"])
check("camera requests don't use up the hourly limit", w.engine.runs_this_hour() <= 3, w.engine.runs_this_hour())
w.cleanup()

scenario("dashboard not connected at the start, then reconnects")
w = W(start="07:00")
w.dash.close(); w.run_until("07:31")
check("07:30: logged that the dashboard isn't connected", logs_with(w, "dashboard not connected at 07:30: the camera goes on as soon as it connects"), w.logs(ID))
w.run_until("07:42")
check("no requests while disconnected", w.camera() == [], w.camera())
w.dash.load(); w.engine_step(); w.dash.poll()
check("reconnect at 07:42: camera on at once, logged", w.dash.on and w.camera() == ["on 11:00"] and logs_with(w, "dashboard connected at 07:42: camera on until 11:00"), (w.dash.on, w.camera(), w.logs(ID)))
w.step(31); w.walk_past(); check("then greets", w.said() == ["Good morning, Alex!"])   # past WARMUP_SECONDS after the reconnect re-armed it
w.cleanup()
w = W(start="07:29")
w.run_until("08:00"); w.dash.close(); w.run_until("08:10"); w.dash.load(); w.step()
check("dashboard gone mid-window and back: camera on again", w.dash.on)
w.cleanup()
w = W(start="07:00")
w.dash.close(); w.run_until("11:01")
check("never connected: gives up at 11:00 and logs it", logs_with(w, "nobody was greeted today"), w.logs(ID))
w.cleanup()

scenario("taskd-api restart")
w = W(start="07:29")
w.run_until("07:35"); w.restart_api(); w.run_until("07:37")
check("camera request sent again, camera on", w.camera().count("on 11:00") == 2 and w.dash.on, (w.camera(), w.dash.on))
check("logged", logs_with(w, "camera was off at 07:35 (reason: schedule)") or logs_with(w, "the camera request had been lost"), w.logs(ID))
w.step(31); w.walk_past(); check("then greets", w.said() == ["Good morning, Alex!"])   # past WARMUP_SECONDS after the restart re-armed it
w.cleanup()

scenario("engine restarts")
w = W(start="07:29")
w.run_until("08:00"); w.start_engine(); w.run_until("08:30")
check("restart mid-window: no second camera-on, still waiting", w.camera() == ["on 11:00"] and w.status(ID)["state"] == "waiting", w.camera())
w.walk_past(); w.start_engine(); w.dash.tap(); w.step(); w.walk_past()
check("greets once across restarts", w.said() == ["Good morning, Alex!"], w.said())
w.cleanup()
w = W(start="07:20")
w.run_until("07:25"); w.at("07:50"); w.start_engine(); w.step(); w.step()
check("engine down at 07:30: window started late", w.camera() == ["on 11:00"] and logs_with(w, "started late at 07:5"), (w.camera(), w.logs(ID)))
w.step(31); w.walk_past(); check("...and greets", w.said() == ["Good morning, Alex!"])   # past WARMUP_SECONDS after the late start re-armed it
w.cleanup()

scenario("nobody home")
w = W(start="07:29")
w.home = []
w.run_until("08:00"); w.walk_past(); w.step(10); w.walk_past(); w.step(10); w.walk_past()
check("no greeting, no wake", w.said() == [] and w.woke() == 0, w.said())
check("logged once per minute, not on every motion", len(logs_with(w, "nobody is home")) == 1, w.logs(ID))
w.run_until("08:02"); w.walk_past()
check("next line counts the ones in between", logs_with(w, "nobody is home: no greeting (+2 more like it in the last minute)"), w.logs(ID))
w.home = ["Alex"]; w.run_until("08:20"); w.walk_past()
check("someone home later in the window: greeted", w.said() == ["Good morning, Alex!"], w.said())
w.cleanup()

scenario("the weekend setting")
w = W(date="2026-10-17", start="07:29", replace={'DAYS = "daily"': 'DAYS = "weekdays"'})
w.run_until("11:01")
check("Saturday with DAYS='weekdays': nothing at all", w.pushed == [] and w.logs(ID) == [], w.pushed)
check("next run shown as Monday 07:30", w.status(ID)["next_run_local"] == "Monday at 07:30", w.status(ID)["next_run_local"])
w.day("2026-10-19", "07:29"); w.run_until("08:00"); w.walk_past()
check("Monday: works", w.said() == ["Good morning, Alex!"], w.said())
w.cleanup()
w = W(start="07:29", replace={'DAYS = "daily"': 'DAYS = "weekends"'})
w.run_until("08:00")
check("Friday with DAYS='weekends': nothing", w.pushed == [], w.pushed)
w.cleanup()

scenario("details")
w = W(start="07:29"); w.home = ["Alex", "Robin"]
w.run_until("08:00"); w.walk_past()
check("two people home: no name", w.said() == ["Good morning!"], w.said())
w.cleanup()
w = W(start="07:29")
w.run_until("10:15"); w.walk_past(seconds=1.0)
check("motion shorter than MIN_MOTION_SECONDS: no greeting, logged", w.said() == [] and logs_with(w, "too short (1 s < 1.5 s)"), w.logs(ID))
w.step(15); w.walk_past(seconds=3.0)
check("10:15 uses the later greeting", w.said() == ["Good morning, Alex! Slow start today?"], w.said())
w.cleanup()
w = W(start="07:29", replace={"OPTIONAL_WEATHER = False": "OPTIONAL_WEATHER = True", "CAMERA_OFF_AFTER = True": "CAMERA_OFF_AFTER = False"})
w.run_until("08:00"); w.walk_past()
check("OPTIONAL_WEATHER adds the weather", w.said() == ["Good morning, Alex! It's 14 degrees and partly cloudy outside. Today: up to 18, down to 9, 20% chance of rain."], w.said())
check("CAMERA_OFF_AFTER=False: camera stays on after greeting", w.camera() == ["on 11:00"] and w.dash.on, w.camera())
w.run_until("11:01")
check("...and goes off at 11:00", w.camera() == ["on 11:00", "off"] and not w.dash.on, w.camera())
w.cleanup()
w = W(start="12:00")
w.engine.command({"cmd": "run_now", "id": ID})
check("Run now outside the window: toasts that the test only works 07:30-11:00, no error, nothing spoken",
      w.toasts() == ["The test only works between 07:30 and 11:00 (motion outside the window is ignored)"] and w.said() == [] and w.errors() == [], (w.toasts(), w.said(), w.errors()))
check("...and doesn't touch the morning state", w.state(ID).get("phase") is None, w.state(ID))
w.cleanup()
w = W(start="08:00")
w.engine.command({"cmd": "run_now", "id": ID})
check("Run now inside the window: arms it and toasts, doesn't speak yet",
      w.toasts() and w.said() == [] and w.errors() == [] and w.status(ID)["state"] == "waiting", (w.toasts(), w.said(), w.status(ID)))
w.step(31); w.walk_past()   # past WARMUP_SECONDS after the test armed the camera
check("...then greets on the next real motion", w.said() == ["Good morning, Alex!"], w.said())
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
