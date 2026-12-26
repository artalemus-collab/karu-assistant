"""Fake-clock tests for automations/welcome_home.py: an arrival arms the dashboard camera, the first motion
greets by name; the MIN_AWAY_MINUTES flapping guard, the COOLDOWN_MINUTES per-person cooldown, two people
arriving, GREET_FIRST_ONLY, a mid-flow restart, quiet hours, a disconnected dashboard, NOTIFY_OTHERS and the
saved YouTube/Navidrome choice (MUSIC_ON_ARRIVAL) -- through the REAL engine, ctx, HTTP client and taskd-api
routers, with a faked Home Assistant (see fakes.py). Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_welcome_home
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
def logs_with(w, text): return [l for l in w.logs("welcome_home") if text in l]

NOREFRESH = {}   # keep_watching's 30 s safety net is cheap here (WATCH_MINUTES is short), so no override needed
def W(**kw):
    w = World("welcome_home.py", start=kw.pop("start", "12:00"), replace=dict(NOREFRESH, **kw.pop("replace", {})), **kw)
    w.known_people = ["Alex", "Robin"]
    return w
def set_home(w, *names):
    """Change exactly who's home and let one poll_people() cycle fire whatever arrive/leave transitions
    that causes, at the current w.now (no time passes, so logged timestamps stay exact) -- and let the fake
    dashboard poll so a camera request this fires is actually picked up (w.dash.on reflects it)."""
    w.home = list(names); w.step(0)
def tick(w, **td):
    """Advance fake time while keeping the fake dashboard's "connected" status fresh (it keeps polling),
    unless it's been closed on purpose (the "dashboard not connected" scenario)."""
    w.now += timedelta(**td)
    if w.dash.open: w.dash.poll()

# 12:00 uses the GREETINGS["06:00"]..["12:00"] bucket: "Good afternoon, {name}!" -- stays clear of 18:00/21:00
# wording some automations tweak by hand; the point of these tests is the behaviour, not the copy.

# ---------------- disabled ----------------
scenario("disabled (enabled=False): nothing happens")
w = World("welcome_home.py", start="12:00")
w.known_people = ["Alex", "Robin"]
next(iter(w.engine.autos.values())).enabled = False
set_home(w); set_home(w, "Alex"); w.walk_past()
check("disabled: nothing happens", w.said() == [] and w.errors() == [], (w.said(), w.errors()))
w.cleanup()

# ---------------- a normal arrival ----------------
scenario("arrival arms the camera; the first motion greets by name")
w = W()
set_home(w)
set_home(w, "Alex")
check("camera armed, logged", w.dash.on and logs_with(w, "camera on until") and logs_with(w, "waiting for motion"), w.logs("welcome_home"))
check("waiting status set", "waiting for the first motion" in (w.status("welcome_home")["waiting_for"] or "").lower(), w.status("welcome_home"))
w.walk_past()
check("greeted by name", w.said() == ["Good afternoon, Alex!"], w.said())
check("logged", logs_with(w, "greeted Alex at 12:00: Good afternoon, Alex!"), w.logs("welcome_home"))
check("dashboard woken (WAKE_SCREEN)", w.woke() == 1, w.woke())
check("camera off again", not w.dash.on, w.dash.on)
w.cleanup()

# ---------------- local face recognition (@on_face): greets the exact person right away ----------------
scenario("a recognized face greets exactly that person, without waiting for plain motion")
w = W()
set_home(w); set_home(w, "Alex")
check("armed for Alex", w.dash.on)
w.face_seen("Alex")
check("greeted by the face event alone, no motion needed", w.said() == ["Good afternoon, Alex!"], w.said())
check("logged via the face path", logs_with(w, "greeted Alex at"), w.logs("welcome_home"))
check("camera off again, nothing left pending", not w.dash.on and w.status("welcome_home")["state"] != "waiting", (w.dash.on, w.status("welcome_home")))
w.cleanup()

scenario("a face event for someone not currently pending does nothing (today's motion-only flow is unaffected)")
w = W()
set_home(w); set_home(w, "Alex")
w.face_seen("Robin")                         # recognized, but Robin never "arrived" -- nothing pending for them
check("no greeting from an unrelated face", w.said() == [], w.said())
check("Alex is still armed and pending", w.dash.on, w.dash.on)
w.walk_past()
check("plain motion still greets the one who actually arrived", w.said() == ["Good afternoon, Alex!"], w.said())
w.cleanup()

scenario("face recognition and plain motion share the same cooldown: never a double greeting")
w = W()
set_home(w); set_home(w, "Alex")
w.face_seen("Alex")                          # the face event greets first and clears the pending entry
check("greeted once via the face event", w.said() == ["Good afternoon, Alex!"], w.said())
w.walk_past()                                # a motion event for the same arrival, right after
check("the later motion event found nothing pending: still only one greeting", w.said() == ["Good afternoon, Alex!"], w.said())
w.cleanup()

scenario("a recognized face during quiet hours: no greeting (same as plain motion)")
w = W(start="21:58")
set_home(w); set_home(w, "Alex")
check("armed just before quiet hours", w.dash.on)
w.now += timedelta(minutes=5)                # now past 22:00
w.face_seen("Alex")
check("no greeting once quiet hours started", w.said() == [], w.said())
w.cleanup()

scenario("no motion within WATCH_MINUTES: gives up, logs it")
w = W(replace={"WATCH_MINUTES = 15": "WATCH_MINUTES = 1"})
set_home(w); set_home(w, "Alex")
w.step(90)
check("gave up, camera off, nothing said", not w.dash.on and w.said() == [] and logs_with(w, "no motion within 1 min of Alex arriving"), w.logs("welcome_home"))
w.cleanup()

# ---------------- quick flapping: no greeting ----------------
scenario("quick GPS flapping (away less than MIN_AWAY_MINUTES): no greeting")
w = W()
set_home(w); set_home(w, "Alex"); w.walk_past()
check("first arrival greeted", w.said() == ["Good afternoon, Alex!"], w.said())
set_home(w)                                 # Alex "leaves"
tick(w, seconds=30)                         # 30 s pass, well under MIN_AWAY_MINUTES (10 min)
set_home(w, "Alex")                          # Alex "arrives" again almost immediately
check("not armed again: no camera request, no greeting", w.said() == ["Good afternoon, Alex!"], w.said())
check("logged as flapping", logs_with(w, "ignored as flapping"), w.logs("welcome_home"))
w.cleanup()

# ---------------- away long enough, but within the per-person cooldown ----------------
scenario("away long enough (not flapping), but within COOLDOWN_MINUTES: skipped")
w = W()
set_home(w); set_home(w, "Alex"); w.walk_past()
check("first arrival greeted", w.said() == ["Good afternoon, Alex!"], w.said())
set_home(w)                                 # Alex leaves
tick(w, minutes=15)                         # away 15 min: past MIN_AWAY_MINUTES (10)...
set_home(w, "Alex")                          # ...but within COOLDOWN_MINUTES (30) of the last greeting
check("not armed: no second greeting (cooldown)", w.said() == ["Good afternoon, Alex!"], w.said())
check("logged as cooldown, not flapping", logs_with(w, "cooldown") and not logs_with(w, "ignored as flapping"), w.logs("welcome_home"))
tick(w, minutes=20)                         # now 35 min since the first greeting: past the cooldown
set_home(w); tick(w, minutes=15); set_home(w, "Alex"); w.walk_past()
check("greeted again once both guards clear", w.said() == ["Good afternoon, Alex!"] * 2, w.said())
w.cleanup()

# ---------------- two people arriving ----------------
scenario("two people arriving together: one combined greeting")
w = W()
set_home(w)
set_home(w, "Alex", "Robin")                  # both arrive in the same poll (fired in roster order: Robin, Alex)
w.walk_past()
check("one combined greeting", w.said() == ["Welcome home, Alex and Robin!"], w.said())
w.cleanup()

scenario("two people arriving at different times: the second gets the 'someone's already home' variant")
w = W()
set_home(w)
set_home(w, "Alex"); w.walk_past()
check("Alex greeted (house was empty)", w.said() == ["Good afternoon, Alex!"], w.said())
tick(w, seconds=15)                         # past the dashboard's 10 s motion rate-limit between the two walk_pasts
set_home(w, "Alex", "Robin"); w.walk_past()
check("Robin greeted with the other variant", w.said() == ["Good afternoon, Alex!", "Welcome home, Robin!"], w.said())
w.cleanup()

scenario("GREET_FIRST_ONLY: only the first person home is greeted")
w = W(replace={"GREET_FIRST_ONLY = False": "GREET_FIRST_ONLY = True"})
set_home(w)
set_home(w, "Alex"); w.walk_past()
check("Alex (first home) greeted", w.said() == ["Good afternoon, Alex!"], w.said())
set_home(w, "Alex", "Robin")
check("Robin (not first) skipped at arrival: no camera armed", not w.dash.on and w.said() == ["Good afternoon, Alex!"], (w.dash.on, w.said()))
check("logged", logs_with(w, "not first home"), w.logs("welcome_home"))
w.cleanup()

# ---------------- a restart in the middle ----------------
scenario("an engine restart doesn't forget last-away / last-greeted / the pending arrival")
w = W()
set_home(w)
set_home(w, "Alex")
check("armed", w.dash.on, w.dash.on)
w.start_engine()                            # service restart: state reloaded from the same sqlite file
check("still armed after restart", w.status("welcome_home")["state"] == "waiting", w.status("welcome_home"))
w.walk_past()
check("still greets after the restart", w.said() == ["Good afternoon, Alex!"], w.said())
set_home(w)
w.start_engine()
tick(w, minutes=3)                          # only 3 min away: still flapping, and the restart didn't forget it
set_home(w, "Alex")
check("the flapping guard survived the restart: still only one greeting", w.said() == ["Good afternoon, Alex!"], w.said())
check("logged as flapping", logs_with(w, "ignored as flapping"), w.logs("welcome_home"))
w.cleanup()

# ---------------- quiet hours ----------------
scenario("quiet hours at arrival time: skipped before the camera is even armed")
w = W(start="23:00")
set_home(w); set_home(w, "Alex")
check("not armed, nothing spoken", not w.dash.on and w.said() == [], (w.dash.on, w.said()))
check("logged: skipped: quiet hours", logs_with(w, "skipped: quiet hours"), w.logs("welcome_home"))
w.cleanup()

scenario("quiet hours arriving mid-motion-wait: cleaned up, no greeting")
w = W(start="21:58")
set_home(w); set_home(w, "Alex")
check("armed just before quiet hours", w.dash.on)
w.step(150)                                 # past 22:00 now
w.walk_past()
check("no greeting once quiet hours started", w.said() == [], w.said())
check("logged and camera off", logs_with(w, "but it is quiet hours") and not w.dash.on, (w.logs("welcome_home"), w.dash.on))
w.cleanup()

# ---------------- dashboard not connected ----------------
scenario("dashboard not connected at arrival: logged, retried once it reconnects")
w = W()
w.dash.close()
w.now += timedelta(seconds=90)              # the dashboard goes quiet for a while (> the 60 s "connected" window)
set_home(w); set_home(w, "Alex")
check("logged: couldn't arm the camera yet", logs_with(w, "dashboard not connected; will keep trying"), w.logs("welcome_home"))
w.dash.load(); w.step()
check("camera comes on once connected", w.dash.on, w.dash.on)
w.walk_past()
check("then greets", w.said() == ["Good afternoon, Alex!"], w.said())
w.cleanup()

# ---------------- notify the other person ----------------
scenario("NOTIFY_OTHERS: texts a person who isn't home yet")
w = W(replace={"NOTIFY_OTHERS = False": "NOTIFY_OTHERS = True"})
set_home(w); set_home(w, "Alex"); w.walk_past()
check("Robin (not home) notified", w.notes == [("mobile_app_robin_phone", "Alex is home", None)], w.notes)
w.cleanup()

# ---------------- music on arrival: MUSIC_ON_ARRIVAL / a saved choice ----------------
scenario("MUSIC_ON_ARRIVAL (Navidrome): starts once greeted")
w = W(replace={'MUSIC_ON_ARRIVAL = "Karl Marx in the Bath"': 'MUSIC_ON_ARRIVAL = "jazz"'})
set_home(w); set_home(w, "Alex"); w.walk_past()
check("music started", w.music == [("play", "jazz")], w.music)
w.cleanup()

scenario("MUSIC_ONLY_IF_NOT_PLAYING: left alone if already playing")
w = W(replace={'MUSIC_ON_ARRIVAL = "Karl Marx in the Bath"': 'MUSIC_ON_ARRIVAL = "jazz"'})
w.music_playing = True
set_home(w); set_home(w, "Alex"); w.walk_past()
check("welcomed, music untouched", w.said() == ["Good afternoon, Alex!"] and w.music == [], (w.said(), w.music))
w.cleanup()

scenario("a saved choice (set from the YouTube tab/panel) takes priority over MUSIC_ON_ARRIVAL")
w = W(replace={'MUSIC_ON_ARRIVAL = "Karl Marx in the Bath"': 'MUSIC_ON_ARRIVAL = "jazz"'})
w.media["welcome_home"] = {"source": "youtube", "video_id": "rFZHOHl-L8A", "playlist_id": None}
set_home(w); set_home(w, "Alex"); w.walk_past()
check("YouTube played; the Navidrome fallback never ran",
      w.youtube() == [{"cmd": "play", "video_id": "rFZHOHl-L8A", "playlist_id": None}] and w.music == [], (w.youtube(), w.music))
w.cleanup()

# ---------------- an arrival from someone not in PEOPLE ----------------
scenario("an arrival from someone not in PEOPLE is ignored")
w = World("welcome_home.py", start="12:00")
w.known_people = ["Alex", "Robin", "Guest"]
set_home(w); set_home(w, "Guest")
check("no camera armed for an unlisted name", not w.dash.on, w.dash.on)
check("logged, not in PEOPLE", logs_with(w, "not in PEOPLE"), w.logs("welcome_home"))
w.cleanup()

# ---------------- Run now / cli run ----------------
scenario("Run now: arms the camera for the first name in PEOPLE, doesn't crash")
w = W()
w.engine.command({"cmd": "run_now", "id": "welcome_home"})
w.dash.poll()
check("no error", w.errors() == [], w.errors())
check("armed for Alex (PEOPLE[0])", w.dash.on, w.dash.on)
w.walk_past()
check("greets", w.said() == ["Good afternoon, Alex!"], w.said())
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
