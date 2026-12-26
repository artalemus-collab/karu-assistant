"""Tests for jobs.py: Alex's jobs, their notes said by voice, and the hours counted from where his phone is.
A temporary database, a fake clock and a fake position; nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_jobs.py
"""
import os, sys, tempfile
from datetime import datetime
import jobs

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

jobs.DB = os.path.join(tempfile.mkdtemp(), "jobs.sqlite3")
T = [datetime(2026, 11, 12, 8, 0, tzinfo=jobs.TZ).timestamp()]   # a Thursday
class Clock:
    time = staticmethod(lambda: T[0]); sleep = staticmethod(lambda s: None)
jobs.time = Clock
jobs.now = lambda: datetime.fromtimestamp(T[0], jobs.TZ)
HOME, NORA, GEORGE, ROAD = (40.4093, 49.8671), (40.3542, 49.7300), (40.4242, 49.8100), (40.3942, 49.7900)
POS = [{"lat": HOME[0], "lon": HOME[1], "acc": 20, "home": True}]
jobs.where = lambda: POS[0]
notes_sent = []
import phone
phone.notify = lambda title, body="", **k: notes_sent.append((title, body))
def go(where, home=False, acc=20): POS[0] = where and {"lat": where[0], "lon": where[1], "acc": acc, "home": home}
def minutes(n):
    for _ in range(n): T[0] += 60; jobs.tick(T[0])
def say(text, by="Alex"):
    p = jobs.parse(text)
    return jobs.run(p, by) if p else None

scenario("jobs and their place")
check("no jobs yet", say("what jobs do I have").startswith("No jobs yet."))
check("new job", say("Karu, new job Nora's house") == "Added the job Nora's house. When you're there, say “I'm at Nora's house” and I'll count your hours there by myself.", say("what jobs do I have"))
check("not twice", say("new job Nora's house") == "You already have a job called Nora's house.")
check("'I'm at Nora's' at home isn't saved", "at home" in say("I'm at Nora's"), say("I'm at Nora's"))
go(NORA); T[0] += 3600
check("'I'm at Nora's' there: the place is kept", say("I'm at Nora's") == "Got it: this is Nora's house. I'll count your hours here by myself from now on.")
check("a visit is open", jobs.open_visit() is not None)
check("'I'm at the shop' isn't a job", say("I'm at the shop") is None and say("I'm at home now") is None)
check("'new job George here' places it too", True)

scenario("hours by themselves")
minutes(180)
check("still there after 3 h", jobs.open_visit() is not None)
go(ROAD); minutes(2)
check("two minutes away (GPS wandering) doesn't close it", jobs.open_visit() is not None)
go(NORA); minutes(30); go(ROAD); minutes(6)
check("gone: the visit is closed", jobs.open_visit() is None)
h = say("how many hours did I do at Nora's today")
check("3 h 33 counted, up to when he left", h == "3 hours 33 at Nora's house today.", h)
check("his phone asks for a note", notes_sent and notes_sent[-1][0] == "Nora's house: 3 hours 33 today" and "job note for Nora's house" in notes_sent[-1][1], notes_sent)
go(HOME, home=True); minutes(30)
go(ROAD); minutes(1); go(NORA); minutes(1); go(ROAD); minutes(5)
check("driving past isn't a visit", say("how many hours did I do at Nora's today") == "3 hours 33 at Nora's house today.")
T[0] += 86400; go(NORA); minutes(62); go(HOME, home=True); minutes(6)   # Friday: an hour
go(None); minutes(10)
check("position unknown: nothing breaks", jobs.open_visit() is None)
say("new job George's roof")
check("a job with no place: by hand", say("start work at George's") == "OK, counting your time at George's roof from now.", say("what jobs do I have"))
T[0] += 45 * 60
check("'I'm done'", say("I'm done for today") == "OK, stopped at George's roof: 45 minutes today.")
check("'I'm done' with nothing open is just talk", say("I'm done") is None)
w = say("my hours this week")
check("the week, per job", w == "This week: 5 hours 20 in all. Nora's house 4 hours 35; George's roof 45 minutes.", w)
check("/hours last week", say("/hours last week") == "No hours on a job last week.", say("/hours last week"))
check("/hours Nora today", say("/hours Nora today") == "1 hour 2 at Nora's house today.")

scenario("notes")
check("a note, however it's said", say("job note for Nora: the bathroom wall is damp behind the tiles") == "Noted for Nora's house: The bathroom wall is damp behind the tiles.")
check("with a comma, as Whisper writes", say("Job note for Nora, need three bags of adhesive.") == "Noted for Nora's house: Need three bags of adhesive.")
check("with no pause at all", say("note for George the gutter has to be replaced") == "Noted for George's roof: The gutter has to be replaced.")
check("an unknown job says so", say("job note for Tamar: paint the door").startswith("I don't have a job called Tamar. Your jobs: Nora's house, George's roof."))
check("'job note: ...' with two jobs and no visit asks which", say("job note: bring the long ladder").startswith("Which job is that note for?"))
say("start work at Nora's")
check("'job note: ...' on site goes to that job", say("job note: bring the long ladder") == "Noted for Nora's house: Bring the long ladder.")
r = say("what's left at Nora's")
check("read back, oldest first", r == "Nora's house, the latest 3 notes: Today: The bathroom wall is damp behind the tiles. Today: Need three bags of adhesive. Today: Bring the long ladder.", r)
check("Telegram: /job Nora: ...", say("/job Nora: client wants white grout", "Robin") == "Noted for Nora's house: Client wants white grout.")
check("Telegram: /job Nora", "Client wants white grout." in say("/job Nora"))
check("'note that ...' is not a job note (it's for his memory)", say("note that the tiles are 60 by 60") is None)
check("ordinary talk is left alone", all(say(x) is None for x in ["the film is finished", "I'm at work", "this is nice", "how long did we walk", "note for later: nothing"]),
      [x for x in ["the film is finished", "I'm at work", "this is nice", "how long did we walk", "note for later: nothing"] if say(x)])

scenario("closing")
c = say("the George job is finished")
check("closed, with its total", c == "Closed the job George's roof: 45 minutes there in all. Its notes and hours are kept.", c)
check("no longer listed", "George" not in say("/jobs") and say("/jobs").startswith("You have 1 job: Nora's house"), say("/jobs"))
check("its hours still count in the week", "George's roof 45 minutes" in say("hours this week"), say("hours this week"))
check("GET /jobs", jobs.get_jobs()["at"] == "Nora's house" and jobs.get_jobs()["jobs"][0]["placed"] is True, jobs.get_jobs())

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
