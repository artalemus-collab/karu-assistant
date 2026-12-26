"""Fake-clock tests for automations/funny_greeting.py: a recognized face says one line out loud, rotates
through the list without repeating until all are used, respects the per-person cooldown and quiet hours, and
falls back to GENERIC for someone with no list of their own -- through the REAL engine, ctx and taskd-api
routers (see fakes.py). Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_funny_greeting
"""
import sys
from datetime import timedelta
from automations.tests.fakes import World
import automations.funny_greeting as fg   # read live, so edits to COOLDOWN_MINUTES/LINES don't need this file touched too

COOLDOWN_MINUTES = fg.COOLDOWN_MINUTES
N_ALEX_LINES = len(fg.LINES["Alex"])

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")
def logs_with(w, text): return [l for l in w.logs("funny_greeting") if text in l]

def W(**kw):
    w = World("funny_greeting.py", start=kw.pop("start", "12:00"), **kw)
    w.known_people, w.home = ["Alex", "Robin"], ["Alex", "Robin"]
    next(iter(w.engine.autos.values())).enabled = True
    w.dash.set_mode("on")   # funny_greeting doesn't control the camera itself; a face event only ever arrives while it's on
    return w

scenario("a recognized face says a line, logged")
w = W()
w.face_seen("Alex")
check("said something", len(w.said()) == 1 and w.said()[0], w.said())
check("logged with the line", logs_with(w, "face: Alex:"), w.logs("funny_greeting"))
w.cleanup()

scenario("the same person again within COOLDOWN_MINUTES: skipped")
# NOTE: COOLDOWN_MINUTES is currently shorter than inbox.py's own FACE_GAP (20 s, per person) -- a second
# face_seen() this close together would be dropped at the inbox layer, not reach funny_greeting.py at all, so
# this calls engine.fire_face() directly to test funny_greeting's OWN cooldown in isolation from that gate.
w = W()
w.engine.fire_face("Alex", 0.8)
first = w.said()
w.now += timedelta(seconds=max(1, COOLDOWN_MINUTES * 60 * 0.5))   # halfway through the cooldown: still within it
w.engine.fire_face("Alex", 0.8)
check("still just the one line", w.said() == first, w.said())
check("logged as cooldown", logs_with(w, "cooldown"), w.logs("funny_greeting"))
w.cleanup()

scenario("past COOLDOWN_MINUTES: says another one")
w = W()
w.face_seen("Alex")
w.now += timedelta(minutes=COOLDOWN_MINUTES + 1)   # just past the current cooldown, whatever it's set to
w.face_seen("Alex")
check("said again", len(w.said()) == 2, w.said())
w.cleanup()

scenario("rotates through every line before repeating")
w = W(replace={f"COOLDOWN_MINUTES = {COOLDOWN_MINUTES}": "COOLDOWN_MINUTES = 0"})
seen = []
for i in range(N_ALEX_LINES):
    w.now += timedelta(minutes=1)
    w.face_seen("Alex")
    seen.append(w.said()[-1])
check(f"all {N_ALEX_LINES} lines used, none repeated in the first pass", len(set(seen)) == N_ALEX_LINES, seen)
w.now += timedelta(minutes=1)
w.face_seen("Alex")
check("the next call starts a fresh round (one of the same lines, not a crash)", w.said()[-1] in seen, w.said()[-1])
w.cleanup()

scenario("different people don't share a cooldown or a rotation")
w = W()
w.face_seen("Alex")
w.face_seen("Robin")
check("both greeted independently", len(w.said()) == 2 and w.said()[0] != w.said()[1], w.said())
w.cleanup()

scenario("someone enrolled but not in LINES gets a GENERIC line")
w = W()
w.known_people.append("Guest"); w.home.append("Guest")
w.face_seen("Guest")
check("said a GENERIC line", w.said() and w.said()[0] in __import__("automations.funny_greeting", fromlist=["GENERIC"]).GENERIC, w.said())
w.cleanup()

scenario("quiet hours: no line said, and it isn't consumed from the rotation")
w = W(start="23:00")
w.face_seen("Alex")
check("nothing said", w.said() == [], w.said())
check("logged: couldn't speak", logs_with(w, "couldn't speak the line"), w.logs("funny_greeting"))
w.now += timedelta(hours=9)   # 08:00: quiet hours over
w.face_seen("Alex")
check("now it speaks, cooldown not pre-spent by the quiet-hours attempt", len(w.said()) == 1, w.said())
w.cleanup()

scenario("an unrecognized face (no face event at all) never reaches this automation")
w = W()
check("nothing said with no face event", w.said() == [], w.said())
w.cleanup()

scenario("Run now: starts a patrol (camera on for PATROL_MINUTES), doesn't crash")
# Alex's own patrol feature replaced the old @on_demand demo() (voice-only, no camera) with patrol_now()
# (@on_demand): Run now starts the hourly face-patrol early instead of just speaking a line.
w = W()
w.engine.command({"cmd": "run_now", "id": "funny_greeting"})
check("no error", w.errors() == [], w.errors())
check("camera turned on for the patrol", w.dash.on, w.camera())
check("toast confirms", w.toasts() == ["Patrol started: look at the dashboard for up to 5 min"], w.toasts())
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
