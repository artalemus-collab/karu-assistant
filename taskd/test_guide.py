"""Tests for guide.py: Karu by buttons. Each step answers with what he says, the next buttons and a text field, and
does the real thing. Temporary files; music, the web and Telegram aren't touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_guide.py
"""
import os, sys, tempfile
from datetime import datetime
import config, music; config.MUSIC_DIR = config.MUSIC_DIR or "(as if Karu Music were here)"
import features, jobs, agenda, lists, meals, reminders, brain, guide

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

tmp = tempfile.mkdtemp()
features.FILE, jobs.DB, agenda.DB, lists.DB = (os.path.join(tmp, n) for n in ("f.json", "j.sqlite3", "a.sqlite3", "l.sqlite3"))
meals.FILE, reminders.FILE, brain.CHAT_DB = (os.path.join(tmp, n) for n in ("m.json", "r.json", "c.sqlite3"))
import sqlite3
sqlite3.connect(brain.CHAT_DB).execute("CREATE TABLE mems(id INTEGER PRIMARY KEY AUTOINCREMENT,text TEXT UNIQUE,source TEXT,created REAL)").connection.commit()
brain.rewarm_soon = lambda: None
N = datetime(2026, 11, 12, 10, 0, tzinfo=agenda.TZ)   # a Thursday
agenda.now = jobs.now = meals.now = lambda: N
agenda.today = reminders.today = lambda: N.date()
jobs.where = lambda: {"lat": 40.35, "lon": 49.73, "acc": 15, "home": False}
labels = lambda r: [b["label"] for b in r["buttons"]]
def tap(r, label, text=""):
    b = next(b for b in r["buttons"] if b["label"] == label)
    return guide.run(b["step"], b["args"], text)
def write(r, text): return guide.run(r["input"]["step"], r["input"]["args"], text)

scenario("start")
h = guide.run("home")
check("the topics", labels(h) == ["Music", "Lists", "Calendar", "Remind me", "Jobs", "Today's meal", "Weather", "Where is everyone", "Recipe", "Memory", "Kombucha"], labels(h))
check("and a field for anything else", h["input"]["step"] == "free")
features.set_on("kombucha", False)
check("what's switched off isn't offered", "Kombucha" not in labels(guide.run("home")))
check("nor done", guide.run("kombucha", {"do": "made"})["say"].startswith("Kombucha is switched off."))
features.set_on("kombucha", True)

scenario("lists")
r = tap(h, "Lists"); check("empty to begin with", r["say"] == "The shopping list is empty." and r["input"]["hint"].startswith("Add to the shopping list"), r)
r = write(r, "milk, eggs and bread")
check("added, and a button per item", r["say"].startswith("Added milk, eggs and bread.") and labels(r)[:3] == ["milk", "eggs", "bread"], r)
r = tap(r, "eggs"); check("a tap ticks it off", r["say"].startswith("Ticked off eggs.") and labels(r)[:2] == ["milk", "bread"], r)
check("back to the start from anywhere", labels(r)[-1] == "Start")

scenario("remind me")
r = tap(h, "Remind me"); r = write(r, "call George")
check("then when", r["say"] == "“call George”. When?" and labels(r)[:4] == ["In an hour", "This evening at 6", "Tomorrow morning at 9", "Tomorrow"], labels(r))
r2 = tap(r, "Tomorrow morning at 9"); check("set", r2["say"] == "I'll remind you tomorrow at 9am: Call George.", r2["say"])
r2 = write(r, "friday at 3pm"); check("or a time of your own", r2["say"] == "I'll remind you tomorrow at 3pm: Call George.", r2["say"])
r2 = write(r, "whenever"); check("no time in it: asked again", "didn't understand" in r2["say"] or "I'll remind you tomorrow" in r2["say"], r2["say"])

scenario("calendar")
r = tap(h, "Calendar"); r = write(r, "dentist tuesday 3pm")
check("added", r["say"] == "Added Dentist on Tuesday at 3pm.", r["say"])
r = tap(r, "Tomorrow"); check("read", "Call George at 9am" in r["say"], r["say"])

scenario("jobs")
r = tap(h, "Jobs"); check("none yet", r["say"].startswith("No jobs yet."))
r = write(r, "Nora's house"); check("made, and its own screen", r["title"] == "Nora's house" and r["say"].startswith("Added the job Nora's house."), r)
check("its buttons", labels(r) == ["Read the notes", "Hours this month", "I'm here now", "Start the clock", "The job is finished", "Other jobs", "Start"], labels(r))
r = write(r, "the wall behind the tiles is damp"); check("a note", r["say"] == "Noted for Nora's house: The wall behind the tiles is damp.", r["say"])
r2 = tap(r, "Read the notes"); check("read back", "The wall behind the tiles is damp." in r2["say"], r2["say"])
r2 = tap(r, "I'm here now"); check("the place is kept", r2["say"].startswith("Got it: this is Nora's house.") and "Stop the clock" in labels(r2), r2)
r2 = tap(r2, "Stop the clock"); check("the clock stops", "stopped at Nora's house" in r2["say"], r2["say"])
r3 = tap(r2, "The job is finished"); check("closing asks first", labels(r3)[:2] == ["Yes, it's finished", "No, keep it"] and len(jobs.all_jobs()) == 1)
r3 = tap(r3, "Yes, it's finished"); check("closed", r3["say"].startswith("Closed the job Nora's house") and jobs.all_jobs() == [], r3["say"])

scenario("memory, kombucha")
r = tap(h, "Memory"); r = write(r, "Nora's house is in Ashford")
check("remembered, with a button to forget", r["say"] == "Okay, I'll remember that: Nora's house is in Ashford." and labels(r)[0] == "Nora's house is in Ashford", r)
r = tap(r, "Nora's house is in Ashford"); check("forgotten", r["say"].startswith("Okay, forgotten") and brain.mems() == [], r["say"])
r = tap(tap(h, "Kombucha"), "I made a batch today"); check("kombucha", r["say"].startswith("Got it, kombucha started today."), r["say"])
check("an unknown step is the start", guide.run("nope")["title"] == "Karu")

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
