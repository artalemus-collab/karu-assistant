"""Tests for features.py: the list of what Karu does, and that a thing switched off isn't done.
Temporary files; nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_features.py
"""
import os, sys, tempfile
from datetime import datetime
import config, music; config.MUSIC_DIR = config.MUSIC_DIR or "(as if Karu Music were here)"
import features, jobs, agenda, meals, debrief, reminders

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

tmp = tempfile.mkdtemp()
features.FILE = os.path.join(tmp, "features.json"); jobs.DB = os.path.join(tmp, "jobs.sqlite3"); agenda.DB = os.path.join(tmp, "agenda.sqlite3")
meals.FILE = os.path.join(tmp, "meals.json"); reminders.FILE = os.path.join(tmp, "reminders.json")
import intent, brain

scenario("the list")
L = features.listing()
ids = [i["id"] for g in L["groups"] for i in g["items"]]
check("three groups", [g["name"] for g in L["groups"]] == ["When you ask", "By himself", "Automations at home"])
check("everything is on to begin with", all(i["on"] for g in L["groups"][:2] for i in g["items"]))
check("each has a name and a line", all(i["name"] and i["what"] for g in L["groups"][:2] for i in g["items"]))
check("conversation and the phone have no switch", [i["id"] for g in L["groups"] for i in g["items"] if not i["switch"]] == ["chat", "phone"])

scenario("asked for while off")
def run(text):
    route, mc = intent.decide(text, fast_only=True)
    return intent._run(text, mc)[0] if mc else None
OFF = lambda n: f"{n} is switched off. You can turn it back on in “What Karu can do”."
for fid, name, text in [("jobs", "Jobs: notes and hours", "new job Nora's house"), ("reminders", "Reminders", "remind me to call George tomorrow"),
                        ("calendar", "Calendar", "add dentist on tuesday at 3pm to the calendar"), ("memory", "Memory", "remember that the tiles are 60 by 60"),
                        ("kombucha", "Kombucha", "I made kombucha"), ("music", "Music", "play some jazz"), ("weather", "Weather", "what's the weather")]:
    features.set_on(fid, False)
    got = run(text)
    check(f"{fid} off: {text!r} isn't done", got == OFF(name), got)
    features.set_on(fid, True)
check("nothing was kept meanwhile", jobs.all_jobs() == [] and agenda.events(agenda.today(), 30) == [] and reminders.status("kombucha")["started"] is None)
check("back on: done", run("new job Nora's house").startswith("Added the job Nora's house."))
features.set_on("calendar", False)
check("reminders still work with the calendar off", run("remind me to call George tomorrow").startswith("I'll remind you tomorrow"))
features.set_on("calendar", True)
features.set_on("lists", False)
check("the brain's tools are held too", brain.to_command("list_add", {"items": ["milk"]}, "add milk", None) == {"target": "say", "say": OFF("Lists")})
features.set_on("lists", True)
try: features.set_on("chat", False); ok = False
except KeyError: ok = True
check("no switch, no switching", ok and features.on("chat"))

scenario("what he does by himself")
N = [datetime(2026, 11, 12, 11, 30, tzinfo=meals.TZ)]
meals.now = lambda: N[0]
check("the meal question is due", meals.due())
features.set_on("meals_ask", False); check("off: not asked", not meals.due()); features.set_on("meals_ask", True)
j = jobs.find("Nora"); jobs.place(j, {"lat": 40.35, "lon": 49.73}); jobs.where = lambda: {"lat": 40.35, "lon": 49.73, "acc": 10, "home": False}
features.set_on("site_hours", False)
for _ in range(4): jobs.tick()
check("hours off: no visit opens", jobs.open_visit() is None)
features.set_on("site_hours", True)
for _ in range(3): jobs.tick()
check("hours on: it does", jobs.open_visit() is not None)

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
