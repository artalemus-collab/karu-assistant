"""Fake-clock tests for automatic music: MUSIC_AFTER_GREETING in morning_greeting.py.
welcome_home.py's own music settings (MUSIC_ON_ARRIVAL etc.) are covered in test_welcome_home.py, alongside
the rest of its behaviour. Through the REAL engine, ctx, HTTP client and taskd-api routers (see fakes.py).
Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_music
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

NOREFRESH = {"CAMERA_REFRESH_SECONDS = 300": "CAMERA_REFRESH_SECONDS = 86400"}
def MG(**kw):
    r = dict(NOREFRESH); r.update(kw.pop("replace", {})); return World("morning_greeting.py", replace=r, **kw)

# ---------------- morning_greeting.py: MUSIC_AFTER_GREETING ----------------
scenario("off by default: a normal greeting starts no music")
w = MG(start="07:29")
w.run_until("08:00"); w.walk_past()
check("greeted", w.said() == ["Good morning, Alex!"], w.said())
check("no music calls at all", w.music == [], w.music)
w.cleanup()

scenario("MUSIC_AFTER_GREETING + MUSIC_VOLUME: starts right after the greeting")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "Chill evening"', "MUSIC_VOLUME = None": "MUSIC_VOLUME = 30"})
w.run_until("08:00"); w.walk_past()
check("greeted, then music played and the volume set", w.said() == ["Good morning, Alex!"] and
      w.music == [("play", "Chill evening"), ("volume", "")] and w.music_volume == 30, (w.said(), w.music, w.music_volume))
w.cleanup()

scenario("MUSIC_ONLY_IF_NOT_PLAYING (the default): leaves music that's already playing alone")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "jazz"'})
w.music_playing = True
w.run_until("08:00"); w.walk_past()
check("greeted, but music untouched", w.said() == ["Good morning, Alex!"] and w.music == [], (w.said(), w.music))
w.cleanup()

scenario("MUSIC_ONLY_IF_NOT_PLAYING = False: starts it anyway")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "jazz"',
                                "MUSIC_ONLY_IF_NOT_PLAYING = True": "MUSIC_ONLY_IF_NOT_PLAYING = False"})
w.music_playing = True
w.run_until("08:00"); w.walk_past()
check("starts even though something was already playing", w.music == [("play", "jazz")], w.music)
w.cleanup()

scenario("no dashboard, no music (and no greeting either, for the same reason)")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "jazz"'})
w.run_until("08:00")
w.dash.walk_past()                        # the motion event lands...
w.now += timedelta(seconds=65)             # ...then the dashboard goes quiet for a while
w.engine_step()                           # only now does the engine process it: nothing is connected any more
check("nothing spoken, nothing played", w.said() == [] and w.music == [], (w.said(), w.music))
w.cleanup()

# ---------------- a saved YouTube/Navidrome choice (set from the YouTube tab/panel) ----------------
scenario("a saved choice takes priority over the MUSIC_AFTER_GREETING fallback")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "jazz"'})
w.media["morning_greeting"] = {"source": "youtube", "video_id": "rFZHOHl-L8A", "playlist_id": None}
w.run_until("08:00"); w.walk_past()
check("greeted", w.said() == ["Good morning, Alex!"], w.said())
check("the saved YouTube video played; the Navidrome fallback never ran",
      w.youtube() == [{"cmd": "play", "video_id": "rFZHOHl-L8A", "playlist_id": None}] and w.music == [], (w.youtube(), w.music))
w.cleanup()

scenario("no saved choice: falls back to MUSIC_AFTER_GREETING as before")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "jazz"'})
w.run_until("08:00"); w.walk_past()
check("Navidrome fallback used; nothing sent to YouTube", w.music == [("play", "jazz")] and w.youtube() == [], (w.music, w.youtube()))
w.cleanup()

scenario("MUSIC_ONLY_IF_NOT_PLAYING: a YouTube video already playing on the dashboard counts as playing")
w = MG(start="07:29", replace={'MUSIC_AFTER_GREETING = ""': 'MUSIC_AFTER_GREETING = "jazz"'})
w.http.post("/dash/event", json={"type": "youtube_state", "playing": True, "video_id": "rFZHOHl-L8A"})
w.run_until("08:00"); w.walk_past()
check("greeted, but music left alone (YouTube already playing)",
      w.said() == ["Good morning, Alex!"] and w.music == [] and w.youtube() == [], (w.music, w.youtube()))
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
