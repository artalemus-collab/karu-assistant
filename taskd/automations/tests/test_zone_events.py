"""Fake-clock tests for automations/zone_events.py: a zone change notifies everyone else in PEOPLE and speaks
on the dashboard, arriving home is NOT announced here (but leaving home is), the MIN_STAY_MINUTES flapping
guard, COOLDOWN_MINUTES per person+zone, NOTIFY_ON_ENTER/LEAVE, NOTIFY_IN_QUIET_HOURS/SPEAK_IN_QUIET_HOURS,
the notification tag, restarts, and Run now -- through the REAL engine, ctx, HTTP client and taskd-api routers,
with a faked Home Assistant and dashboard (see fakes.py). Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_zone_events
"""
import sys
from datetime import timedelta
from automations.tests.fakes import World

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")
def logs_with(w, text): return [l for l in w.logs("zone_events") if text in l]

def W(**kw):
    w = World("zone_events.py", start=kw.pop("start", "12:00"), replace=kw.pop("replace", {}), **kw)
    w.known_people = ["Alex", "Robin"]
    w.home = ["Alex"]; w.step(0)   # baseline: Alex home (so SPEAK's "someone home" check passes), Robin away (not_home)
    return w                      # -- deliberately NOT both home, so a plain zone entry/exit doesn't also fire
                                   # a "left home"/"entered home" side event for whichever person it's testing

# ---------------- a real zone change: notified and spoken ----------------
scenario("Robin enters a work zone: Alex is notified and it's spoken on the dashboard")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
check("Alex notified with the exact HA zone name", w.notes == [("mobile_app_alex_phone", "Robin arrived at Robin's work", "zone:robin")], w.notes)
check("spoken with the friendlier label", w.said() == ["Robin arrived at work"], w.said())
check("logged", logs_with(w, "Robin entered Robin's work: notified [Alex:ok], spoken [ok]"), w.logs("zone_events"))
w.cleanup()

scenario("Robin doesn't get notified about Robin")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
check("only Alex in the notes", all(n[0] != "mobile_app_robin_phone" for n in w.notes), w.notes)
w.cleanup()

# ---------------- arriving home is NOT announced here; leaving home IS ----------------
scenario("arriving home: not announced (welcome_home.py / arrival_notify.py handle that)")
w = W()                                    # baseline: Alex home, Robin away -- untouched by the step below
w.home = ["Alex", "Robin"]; w.step(0)        # only Robin's state changes: not_home -> home
check("nothing notified for Robin arriving home", w.notes == [], w.notes)
check("nothing spoken either", w.said() == [], w.said())
check("logged why", logs_with(w, "entered home: not announced here"), w.logs("zone_events"))
w.cleanup()

scenario("leaving home: announced like any other zone")
w = W()
w.home = []; w.step(0)                     # Alex leaves home
check("Robin notified that Alex left home", w.notes == [("mobile_app_robin_phone", "Alex left home", "zone:alex")], w.notes)
check("logged", logs_with(w, "Alex left home: notified"), w.logs("zone_events"))
w.cleanup()

# ---------------- not_home is never a real place ----------------
scenario("not_home (no recognized zone) is never announced, entering or leaving")
w = W()
w.zones["Alex"] = "somewhere_else"; w.step(0)   # Alex leaves home into a transient not_home-like state first
w.notes.clear(); w.lines.clear()
w.zones["Alex"] = "not_home"; w.step(0)
check("no notification for not_home", w.notes == [], w.notes)
w.cleanup()

# ---------------- MIN_STAY_MINUTES: a brief visit's leave is ignored ----------------
scenario("MIN_STAY_MINUTES: leaving a zone soon after entering it is ignored as flapping")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
check("entered: notified", len(w.notes) == 1, w.notes)
w.now += timedelta(minutes=1)               # under MIN_STAY_MINUTES (3)
w.zones["Robin"] = "home"; w.step(0)
check("left after only 1 min: no new notification for the leave", len(w.notes) == 1, w.notes)
check("logged as flapping", logs_with(w, "ignored as flapping"), w.logs("zone_events"))
w.cleanup()

scenario("past MIN_STAY_MINUTES: leaving is announced normally")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
w.now += timedelta(minutes=4)                # past MIN_STAY_MINUTES (3)
w.zones["Robin"] = "not_home"; w.step(0)      # leaves work (into not_home, which itself isn't announced)
check("the leave(work) was notified (even though enter(not_home) right after wasn't)",
      any(n[1] == "Robin left Robin's work" for n in w.notes), w.notes)
w.cleanup()

# ---------------- COOLDOWN_MINUTES per person and zone ----------------
scenario("COOLDOWN_MINUTES: the same person+zone+change doesn't repeat too soon")
def n_work_arrivals(w): return sum(1 for n in w.notes if n[1] == "Robin arrived at Robin's work")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
check("first enter notified", n_work_arrivals(w) == 1, w.notes)
w.zones["Robin"] = "home"; w.step(0)          # leaves work (flapping: 0 min stay) then arrives home (not announced) -- silent
w.now += timedelta(minutes=5)
w.zones["Robin"] = "Robin's work"; w.step(0)   # re-enters work 5 min after the first enter: within COOLDOWN_MINUTES (10)
check("re-entering within COOLDOWN_MINUTES of the first enter: not notified again", n_work_arrivals(w) == 1, w.notes)
check("logged as cooldown", logs_with(w, "cooldown"), w.logs("zone_events"))
w.now += timedelta(minutes=11)
w.zones["Robin"] = "home"; w.step(0)
w.now += timedelta(minutes=1)
w.zones["Robin"] = "Robin's work"; w.step(0)   # now 17 min after the first enter: past COOLDOWN_MINUTES
check("past the cooldown: notified again", n_work_arrivals(w) == 2, w.notes)
w.cleanup()

# ---------------- NOTIFY_ON_ENTER / NOTIFY_ON_LEAVE ----------------
scenario("NOTIFY_ON_ENTER = False: entering a zone isn't texted, but is still spoken")
w = W(replace={"NOTIFY_ON_ENTER = True": "NOTIFY_ON_ENTER = False"})
w.zones["Robin"] = "Robin's work"; w.step(0)
check("not notified", w.notes == [], w.notes)
check("still spoken", w.said() == ["Robin arrived at work"], w.said())
w.cleanup()

scenario("NOTIFY_ON_LEAVE = False: leaving a zone isn't texted")
w = W(replace={"NOTIFY_ON_LEAVE = True": "NOTIFY_ON_LEAVE = False"})
w.home = []; w.step(0)                     # Alex leaves home
check("not notified for the leave", w.notes == [], w.notes)
w.cleanup()

# ---------------- quiet hours: notify and speak are independently controllable ----------------
scenario("NOTIFY_IN_QUIET_HOURS = True (default), SPEAK_IN_QUIET_HOURS = False (default): texts but doesn't speak")
w = W(start="23:00")
w.zones["Robin"] = "Robin's work"; w.step(0)
check("still texted at night", len(w.notes) == 1, w.notes)
check("not spoken at night", w.said() == [], w.said())
check("logged speak skipped", logs_with(w, "spoken [skipped: quiet hours]"), w.logs("zone_events"))
w.cleanup()

scenario("NOTIFY_IN_QUIET_HOURS = False: silenced at night too")
w = W(start="23:00", replace={"NOTIFY_IN_QUIET_HOURS = True": "NOTIFY_IN_QUIET_HOURS = False"})
w.zones["Robin"] = "Robin's work"; w.step(0)
check("not texted at night", w.notes == [], w.notes)
check("logged", logs_with(w, "notified [skipped: quiet hours]"), w.logs("zone_events"))
w.cleanup()

# ---------------- speak needs someone home + a connected dashboard ----------------
scenario("nobody home: not spoken (still notified)")
w = W()
w.home = []; w.step(0)                     # Alex leaves home too (announced, separately) -- not what's being tested
w.notes.clear(); w.lines.clear()
w.zones["Robin"] = "Robin's work"; w.step(0)
check("notified", len(w.notes) == 1, w.notes)
check("not spoken: nobody home", w.said() == [], w.said())
check("logged", logs_with(w, "spoken [skipped: nobody home]"), w.logs("zone_events"))
w.cleanup()

scenario("dashboard not connected: not spoken (ctx.say itself skips it)")
w = W()
w.dash.close()
w.now += timedelta(seconds=90)
w.zones["Robin"] = "Robin's work"; w.step(0)
check("not spoken: dashboard offline", w.said() == [], w.said())
w.cleanup()

# ---------------- the tag replaces, not piles up ----------------
scenario("the tag is per person: repeated zone changes for the same person reuse the same tag")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
tag1 = w.notes[0][2]
w.now += timedelta(minutes=11)
w.zones["Robin"] = "not_home"; w.step(0)      # leave(work) notified; enter(not_home) isn't
tag2 = next(n[2] for n in w.notes if n[1].startswith("Robin left"))
check("same tag both times", tag1 == tag2 == "zone:robin", (tag1, tag2))
w.cleanup()

# ---------------- an unlisted person is ignored ----------------
scenario("a zone change from someone not in PEOPLE is ignored, silently")
w = World("zone_events.py", start="12:00")
w.known_people = ["Alex", "Robin", "Guest"]
w.home = ["Alex", "Robin", "Guest"]; w.step(0)
w.zones["Guest"] = "somewhere"; w.step(0)
check("nothing notified or spoken for an unlisted name", w.notes == [] and w.said() == [], (w.notes, w.said()))
w.cleanup()

# ---------------- restarts: no lost state ----------------
scenario("a restart doesn't forget the per-zone entry time or the cooldown")
w = W()
w.zones["Robin"] = "Robin's work"; w.step(0)
check("notified once", len(w.notes) == 1, w.notes)
w.start_engine()                            # service restart: state reloaded from the same sqlite file
w.now += timedelta(minutes=1)                # still under MIN_STAY_MINUTES since the restart
w.zones["Robin"] = "home"; w.step(0)
check("the flapping guard survived the restart: the brief leave is still ignored", logs_with(w, "ignored as flapping"), w.logs("zone_events"))
w.cleanup()

# ---------------- Run now ----------------
scenario("Run now: simulates Robin arriving at work, bypassing cooldowns and quiet hours")
w = W(start="23:30")                        # quiet hours; demo() should still go through (force=True)
w.engine.command({"cmd": "run_now", "id": "zone_events"})
check("no error", w.errors() == [], w.errors())
check("Alex notified", any(n[0] == "mobile_app_alex_phone" and n[1] == "Robin arrived at Robin's work" for n in w.notes), w.notes)
check("spoken despite quiet hours (force=True)", w.said() == ["Robin arrived at work"], w.said())
check("toast confirms", w.toasts() == ["Test: simulated Robin arriving at work"], w.toasts())
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
