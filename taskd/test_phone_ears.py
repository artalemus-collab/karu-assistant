"""phone.from_phone_ears: which words from the phone's own Whisper are enough, and which ask for the audio. With a throwaway
contact and app list; nothing real is read or written, and hub's music is faked.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_phone_ears.py
"""
import sqlite3
import agenda, control, hub, phone

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))

phone._house_can_play = lambda: False
hub.play_on_phone = lambda q="": ("Shuffling.", {"type": "play", "label": "Shuffle" if not q else q, "tracks": []})
m = sqlite3.connect(":memory:"); m.row_factory = sqlite3.Row
m.executescript("CREATE TABLE contacts(id TEXT,name TEXT,numbers TEXT,emails TEXT);CREATE TABLE events(id INTEGER,kind TEXT,key TEXT,ts INTEGER,data TEXT);CREATE TABLE apps(pkg TEXT,label TEXT);CREATE TABLE calendar(id TEXT,title TEXT,start INT,end INT,all_day INT,location TEXT,cal TEXT);")
m.execute("insert into contacts values('1','Robin','[\"+1555\"]','[]')"); m.execute("insert into apps values('com.reddit','Reddit')")
class C:
    def __getattr__(s, k): return getattr(m, k)
    def close(s): pass
phone.db = lambda: C()
before = len(agenda.events(agenda.today(), 60))

for t, kind in [("Post the music", "media"), ("Next song.", "media"), ("Hey, Karu. Pause the music.", "media"), ("Hey Karu, next song", "media"), ("Set a timer for ten minutes.", "timer"),
                ("Set an alarm for 7am", "alarm"), ("Turn on the music.", "play"), ("Scroll down", "control"), ("What's on my screen?", "control"), ("Hey, Karu. What time is it? Set a timer for 5 minutes", "timer")]:
    r = phone.from_phone_ears(t, "playing:Karu")
    check(f"{t!r} is enough: {kind}", r is not None and r[1] and r[1]["type"] == kind, r)
for t in ["Hey Caro, can you turn on the music?", "Hey, Karoo. Next song.", "Hei Caru, pause the music"]:
    check(f"{t!r}: the name is taken off however it's written", phone.from_phone_ears(t, "playing:Karu") is not None)
check("'caro is late' keeps its words", phone._plain("caro is late") == "caro is late")
check("'Pose the music' means pause too", phone.from_phone_ears("Can you pose the music?", "playing:Karu")[1]["cmd"] == "pause")
check("'Post the music' really means pause", phone.from_phone_ears("Post the music", "playing:Karu")[1]["cmd"] == "pause")
for t in ["Text Robin I am late", "Call Robin", "Call Robin on WhatsApp", "Send Robin a WhatsApp saying hi", "Play some jazz", "Add dentist friday 3pm to the calendar",
          "Search for cats on Reddit", "What did Robin say", "Tell me a joke", "Good morning", "post a photo", "Post on Reddit"]:
    check(f"{t!r} asks for the audio", phone.from_phone_ears(t, "playing:Karu") is None)
    control.SESS.clear()
check("no calendar event was added", len(agenda.events(agenda.today(), 60)) == before)
print("\nALL PASS" if not failed else f"\n{failed} FAILED")
raise SystemExit(1 if failed else 0)
