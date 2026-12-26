"""Commands.java (the phone's own plain commands) against phone.py: whenever the phone answers, the server must agree on what
happens. A null on the phone is always safe (the server decides); COVERED phrases must be answered there. With a throwaway
contact and app list: nothing real is read or written.

    cd ~/karu/taskd && . ~/android/env.sh && ~/karu/venv/bin/python test_commands.py
"""
import json, os, sqlite3, subprocess, sys, tempfile
import config
from datetime import datetime
import agenda, control, hub, phone

APPS = {"gmail": ["com.google.android.gm", "Gmail"], "pinterest": ["com.pinterest", "Pinterest"], "maps": ["com.google.android.apps.maps", "Maps"], "google": ["com.google.android.googlequicksearchbox", "Google"],
        "google earth": ["com.google.earth", "Google Earth"], "spotify": ["com.spotify.music", "Spotify"], "reddit": ["com.reddit.frontpage", "Reddit"], "chrome": ["com.android.chrome", "Chrome"],
        "settings": ["com.android.settings", "Settings"], "clock": ["com.google.android.deskclock", "Clock"]}
NAMES = ["Robin", "Tom Archer", "Mom", "Sara Lee", "Alex"]

m = sqlite3.connect(":memory:"); m.row_factory = sqlite3.Row
m.executescript("CREATE TABLE contacts(id TEXT,name TEXT,numbers TEXT,emails TEXT);CREATE TABLE events(id INTEGER,kind TEXT,key TEXT,ts INTEGER,data TEXT);CREATE TABLE apps(pkg TEXT,label TEXT);CREATE TABLE calendar(id TEXT,title TEXT,start INT,end INT,all_day INT,location TEXT,cal TEXT);")
for i, n in enumerate(NAMES): m.execute("insert into contacts values(?,?,?,'[]')", (str(i), n, json.dumps(["+1" + str(i)])))
for a in APPS.values(): m.execute("insert into apps values(?,?)", a)
class C:
    def __getattr__(s, k): return getattr(m, k)
    def close(s): pass
phone.db = lambda: C()
phone._house_can_play = lambda: True
hub.play_on_phone = lambda q="": ("Shuffling.", {"type": "play", "label": "Shuffle", "tracks": []})
hub.house_to_phone = lambda: ("Moved.", {"type": "play", "label": "x", "tracks": []})
agenda_before = len(agenda.events(agenda.today(), 60))
real_cal = phone._calendar
phone._calendar = lambda c, t: None if (agenda.parse(t) or {}).get("action") == "add" else real_cal(c, t)   # no real events

COVERED = ["Next song.", "next", "skip this song", "Can you switch to the next song?", "Hey Karu, play the next song", "Hey, Karu. Next song please", "go to the next song", "another song", "change the song",
           "Can you pause the music?", "Post the music", "Can you pose the music?", "stop", "stop the music", "turn off the music", "previous song", "go back to the previous song", "the last song", "go back", "resume the music", "continue",
           "Set a timer for ten minutes.", "Can you set the timer for 10 seconds?", "set a timer for 1 minute", "a five minute timer", "set a timer for an hour and a half", "set a timer for half an hour", "start a timer for 90 seconds", "wake me up in 20 minutes",
           "Set an alarm for 7am", "set an alarm for 7", "Can you put the alarm at 3.30?", "put the alarm at 3.30 pm", "set an alarm for 1530", "wake me up at 6:45", "wake me up at 7", "set alarm for half past six", "alarm at midnight", "set an alarm for quarter to eight", "Set the alarm", "set an alarm for noon tomorrow", "show my alarms", "cancel my alarm", "stop the alarms",
           "Can you open Gmail?", "open pinterest", "Open Maps", "launch spotify", "open the clock app", "open google", "open gmail on my phone", "Hey Karu, open Chrome", "open Pinterst", "open Reddit", "pause on my phone", "next song on my phone"]
SEEN_BY_SERVER_FIRST = ["what's on my screen", "show my notifications", "text Robin I am late", "call Robin", "call Robin on WhatsApp", "any whatsapp messages", "what did Robin say", "read my messages", "server status", "how is the server", "show me photos of the beach", "photos of Robin", "open photos", "open the gallery",
                        "open my files", "show my calendar", "open calendar", "what's on my calendar", "add dentist friday 3pm to the calendar", "play some jazz", "play on my phone", "play jazz on my phone", "turn on the music on my phone", "put it on my phone", "turn on hey karu", "stop listening", "go home", "go to the home screen", "scroll down",
                        "open reddit and like the first post", "search for cats on reddit", "tell me a joke", "good morning", "what time is it", "what is the weather", "how do i set an alarm", "open the recipe", "show me the weather", "start the music", "play", "listen to this song", "next week", "call it a day", "who is next", "I want to go back home", "take me back", "the next day", "set the table", "what do you think about alarms", "it's five minutes away", "open home assistant", "open music", "show the lights", "stop it", "skip it", "what time is the alarm", "is there an alarm tomorrow", "alarm", "timer", "set a timer", "a good timer", "the timer is broken", "set the alarm clock"]
ALL = COVERED + SEEN_BY_SERVER_FIRST
now = datetime.now(phone.TZ); mins = now.hour * 60 + now.minute
CASES = [("playing:Karu", False), ("paused:Spotify", False), ("", False)]

d = tempfile.mkdtemp(); pkg = os.path.join(d, "net/karu/phone"); os.makedirs(pkg)
open(os.path.join(pkg, "Commands.java"), "w", encoding="utf-8").write(open(config.root("android/app/src/main/java/net/karu/phone/Commands.java"), encoding="utf-8").read())
open(os.path.join(pkg, "Run.java"), "w", encoding="utf-8").write("""package net.karu.phone;
import java.util.*; import java.nio.file.*;
public class Run { public static void main(String[] a) throws Exception {
  java.io.PrintStream o = new java.io.PrintStream(System.out, true, "UTF-8");
  Map<String,String[]> apps = new LinkedHashMap<>();
  for (String l : Files.readAllLines(Path.of(a[0]))) { String[] x = l.split("\\t"); apps.put(x[0], new String[]{x[1], x[2]}); }
  List<String> names = Files.readAllLines(Path.of(a[1]));
  int now = Integer.parseInt(a[3]);
  for (String l : Files.readAllLines(Path.of(a[2]))) { String[] x = l.split("\\t", -1);
    if (x[0].equals("fast")) { Commands.Hit h = Commands.fast(x[3], x[1], now, x[2].equals("1"), false, apps);
      o.println(h == null ? "-" : h.kind + "\\t" + h.say + "\\t" + h.cmd + "\\t" + h.pkg + "\\t" + h.hour + "\\t" + h.minute + "\\t" + h.seconds + "\\t" + h.label); }
    else { Commands.Hit h = Commands.offline(x[3], names); o.println(h == null ? "-" : h.kind + "\\t" + h.say + "\\t" + h.name + "\\t" + h.body); }
  }}}""")
f_apps = os.path.join(d, "apps.txt"); open(f_apps, "w").write("\n".join(f"{k}\t{v[0]}\t{v[1]}" for k, v in APPS.items()) + "\n")
f_names = os.path.join(d, "names.txt"); open(f_names, "w").write("\n".join(NAMES) + "\n")
OFFLINE = ["call Robin", "Can you call Tom?", "call Robyn", "text Robin I am late", "text Tom Archer hi there", "text Mom, on my way", "send a text to Sara saying see you", "call Robin on WhatsApp", "WhatsApp call Mom", "call it a day", "call the bank", "text nobody hello", "ring the bell", "tell me a joke"]
rows = [("fast", med, "0", t) for med, _ in CASES for t in ALL] + [("fast", "playing:Karu", "1", t) for t in ["what about 3.30pm", "I set 330 today", "make it 7 instead", "no, at 6:45 in the morning", "what is 10 plus 5", "set a timer for 10 seconds", "7"]]
rows += [("off", "", "", t) for t in OFFLINE]
f_in = os.path.join(d, "in.txt"); open(f_in, "w", encoding="utf-8").write("\n".join("\t".join(r) for r in rows) + "\n")
subprocess.run(["javac", "-encoding", "UTF-8", "-d", d, os.path.join(pkg, "Commands.java"), os.path.join(pkg, "Run.java")], check=True)
out = subprocess.run(["java", "-cp", d, "net.karu.phone.Run", f_apps, f_names, f_in, str(mins)], check=True, capture_output=True, text=True, encoding="utf-8").stdout.split("\n")[:-1]

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    if not ok: print("FAIL " + name + (f"   [{detail}]" if detail else ""))
answered = set(); n = 0
for (kind, med, recent, t), got in zip(rows, out):
    if kind != "fast": continue
    phone._alarm_asked.clear()
    if recent == "1": phone._alarm_asked[False] = __import__("time").time()
    control.SESS.clear()
    fixed = t
    for rx, to in phone.LOCAL_SLIPS: fixed = rx.sub(to, fixed)   # only for the phone's own Whisper, which is whose words these are
    p = phone.answer(fixed, med)
    a = (p[1] or {}) if p else {}
    n += 1
    if got == "-": continue
    answered.add(t)
    j = got.split("\t")
    what = f"{t!r} with {med!r}"
    check(what + ": the server must answer too", p is not None, got)
    if not p: continue
    check(what + ": same words", j[1] == p[0], f"phone {j[1]!r}, server {p[0]!r}")
    if j[0] == "media": check(what + ": same media", a.get("type") == "media" and a.get("cmd") == j[2], (j, a))
    elif j[0] == "alarm": check(what + ": same alarm", a.get("type") == "alarm" and (a.get("hour"), a.get("minute"), a.get("label")) == (int(j[4]), int(j[5]), j[7]), (j, a))
    elif j[0] == "timer": check(what + ": same timer", a.get("type") == "timer" and (a.get("seconds"), a.get("label")) == (int(j[6]), j[7]), (j, a))
    elif j[0] == "open": check(what + ": same app", a.get("type") == "open" and a.get("pkg") == j[3], (j, a))
    elif j[0] == "show_alarms": check(what + ": alarms", a.get("type") == "show_alarms", (j, a))
    elif j[0] in ("ask_alarm", "none"): check(what + ": no action", not a, (j, a))
    else: check(what + ": unknown kind", False, j)
for t in COVERED:
    check(f"{t!r} should be answered on the phone in at least one state", t in answered)
for t in SEEN_BY_SERVER_FIRST:
    pass
print(f"{n} phrase and state pairs compared; {len(answered)} answered on the phone")
for (kind, _, _, t), got in zip(rows, out):
    if kind == "off":
        r = phone.find_contact(C(), "x") if False else None
        print(f"  offline {t!r} -> {got.split(chr(9))[1] if got != '-' else '(not understood)'}")
check("no calendar event was added", len(agenda.events(agenda.today(), 60)) == agenda_before)
print("\nALL PASS" if not failed else f"\n{failed} FAILED")
sys.exit(1 if failed else 0)
