"""Fake-clock tests for automations/arrival_notify.py: an arrival texts everyone else in PEOPLE right away (no
camera/motion needed), the MIN_AWAY_MINUTES flapping guard, the COOLDOWN_MINUTES per-person cooldown,
NOTIFY_ON_LEAVE, NOTIFY_IN_QUIET_HOURS, the notification tag, restarts, and Run now -- through the REAL engine,
ctx, HTTP client and taskd-api routers, with a faked Home Assistant (see fakes.py). Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_arrival_notify
"""
import sys
from datetime import timedelta
from automations.tests.fakes import World
import persona

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")
def logs_with(w, text): return [l for l in w.logs("arrival_notify") if text in l]

def W(**kw):
    w = World("arrival_notify.py", start=kw.pop("start", "12:00"), replace=kw.pop("replace", {}), **kw)
    w.known_people = ["Alex", "Robin"]
    return w
def set_home(w, *names):
    w.home = list(names); w.step(0)

# ---------------- a normal arrival ----------------
scenario("Alex arrives: Robin is notified immediately, no camera/motion involved")
w = W()
set_home(w)
set_home(w, "Alex")
check("Robin notified", w.notes == [("mobile_app_robin_phone", "Alex is home (12:00)", "arrival:alex")], w.notes)
check("logged", logs_with(w, "Alex is home: notified Robin: ok"), w.logs("arrival_notify"))
check("no camera touched", w.camera() == [], w.camera())
w.cleanup()

scenario("Alex doesn't get notified about Alex")
w = W()
set_home(w)
set_home(w, "Alex")
check("only Robin in the notes, never Alex", all(n[0] != "mobile_app_alex_phone" for n in w.notes), w.notes)
w.cleanup()

scenario("two people arriving together: each notifies the other")
w = W()
set_home(w)
set_home(w, "Alex", "Robin")
check("two notifications, one each way", len(w.notes) == 2 and {n[0] for n in w.notes} == {"mobile_app_alex_phone", "mobile_app_robin_phone"}, w.notes)
w.cleanup()

# ---------------- flapping ----------------
scenario("quick GPS flapping (away less than MIN_AWAY_MINUTES): no notification")
w = W()
set_home(w); set_home(w, "Alex")
check("first arrival notified", len(w.notes) == 1, w.notes)
set_home(w)                                  # Alex "leaves"
w.now += timedelta(seconds=30)               # well under MIN_AWAY_MINUTES (10 min)
set_home(w, "Alex")                           # Alex "arrives" again almost immediately
check("not notified again: still just the one", len(w.notes) == 1, w.notes)
check("logged as flapping", logs_with(w, "ignored as flapping"), w.logs("arrival_notify"))
w.cleanup()

# ---------------- cooldown ----------------
scenario("away long enough (not flapping), but within COOLDOWN_MINUTES: skipped")
w = W()
set_home(w); set_home(w, "Alex")
check("first arrival notified", len(w.notes) == 1, w.notes)
set_home(w)
w.now += timedelta(minutes=15)               # past MIN_AWAY_MINUTES (10)...
set_home(w, "Alex")                           # ...but within COOLDOWN_MINUTES (30) of the last notification
check("not notified again: cooldown", len(w.notes) == 1, w.notes)
check("logged as cooldown, not flapping", logs_with(w, "cooldown") and not logs_with(w, "ignored as flapping"), w.logs("arrival_notify"))
w.now += timedelta(minutes=20)               # now 35 min since the first notification: past the cooldown
set_home(w); w.now += timedelta(minutes=15); set_home(w, "Alex")
check("notified again once both guards clear", len(w.notes) == 2, w.notes)
w.cleanup()

# ---------------- NOTIFY_ON_LEAVE ----------------
scenario("NOTIFY_ON_LEAVE = False (default): leaving says nothing")
w = W()
set_home(w, "Alex", "Robin")
w.notes.clear()
set_home(w)                                  # both leave
check("nothing sent on leaving", w.notes == [], w.notes)
w.cleanup()

scenario("NOTIFY_ON_LEAVE = True: leaving notifies too, with its own cooldown")
w = W(replace={"NOTIFY_ON_LEAVE = False": "NOTIFY_ON_LEAVE = True"})
set_home(w, "Alex", "Robin")
w.notes.clear()
set_home(w, "Robin")                          # Alex leaves
check("Robin notified that Alex left", w.notes == [("mobile_app_robin_phone", "Alex left (12:00)", "arrival:alex")], w.notes)
set_home(w, "Alex", "Robin"); set_home(w, "Robin")   # Alex leaves again right away
check("leave cooldown: not notified again so soon", len(w.notes) == 1, w.notes)
w.cleanup()

# ---------------- quiet hours ----------------
scenario("NOTIFY_IN_QUIET_HOURS = True (default): still texts at night")
w = W(start="23:00")
set_home(w); set_home(w, "Alex")
check("notified even during quiet hours", len(w.notes) == 1, w.notes)
w.cleanup()

scenario("NOTIFY_IN_QUIET_HOURS = False: silenced 22:00-07:00")
w = W(start="23:00", replace={"NOTIFY_IN_QUIET_HOURS = True": "NOTIFY_IN_QUIET_HOURS = False"})
set_home(w); set_home(w, "Alex")
check("not notified during quiet hours", w.notes == [], w.notes)
check("logged", logs_with(w, "skipped: quiet hours"), w.logs("arrival_notify"))
w.now += timedelta(hours=9)                  # 08:00: quiet hours over
set_home(w); set_home(w, "Robin")
check("notified once quiet hours end", len(w.notes) == 1, w.notes)
w.cleanup()

# ---------------- the notification tag ----------------
scenario("the tag replaces, not piles up: same tag for repeated arrivals of the same person")
w = W()
set_home(w); set_home(w, "Alex")
tag1 = w.notes[0][2]
w.now += timedelta(minutes=45)
set_home(w); w.now += timedelta(minutes=15); set_home(w, "Alex")
tag2 = w.notes[1][2]
check("same tag both times (a later one replaces the earlier one on the phone)", tag1 == tag2 == "arrival:alex", (tag1, tag2))
w.cleanup()

# ---------------- an arrival from someone not in PEOPLE ----------------
scenario("an arrival from someone not in PEOPLE is ignored")
w = World("arrival_notify.py", start="12:00")
w.known_people = ["Alex", "Robin", "Guest"]
set_home(w); set_home(w, "Guest")
check("nobody notified for an unlisted name", w.notes == [], w.notes)
check("logged, not in PEOPLE", logs_with(w, "not in PEOPLE"), w.logs("arrival_notify"))
w.cleanup()

# ---------------- restarts: no lost state ----------------
scenario("a restart doesn't forget last-away or last-notified (no double notification, flapping guard survives)")
w = W()
set_home(w); set_home(w, "Alex")
check("notified once", len(w.notes) == 1, w.notes)
w.start_engine()                             # service restart: state reloaded from the same sqlite file
set_home(w)
w.now += timedelta(minutes=3)                # only 3 min away: still flapping, and the restart didn't forget it
set_home(w, "Alex")
check("the flapping guard survived the restart: still only one notification", len(w.notes) == 1, w.notes)
check("logged as flapping", logs_with(w, "ignored as flapping"), w.logs("arrival_notify"))
w.cleanup()

# ---------------- Run now / cli run: delivery test ----------------
scenario("Run now: sends a test notification to everyone except PEOPLE[0]")
w = W()
w.engine.command({"cmd": "run_now", "id": "arrival_notify"})
check("no error", w.errors() == [], w.errors())
check("Robin (not PEOPLE[0]) got the test text; Alex (PEOPLE[0]) didn't", w.notes == [("mobile_app_robin_phone", f"Test from {persona.name()}", "arrival:test:robin")], w.notes)
check("toast confirms", w.toasts() == ["Sent a test notification to Robin"], w.toasts())
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
