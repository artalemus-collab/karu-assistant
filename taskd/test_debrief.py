"""Tests for debrief.py: the evening's three questions about the day's site (a note, the calendar, the shopping list)
and Sunday's hours. Telegram, the clock and Alex's position are faked; temporary databases, nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_debrief.py
"""
import os, sys, tempfile
from datetime import datetime
import jobs, debrief, lists, agenda, telegram

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

tmp = tempfile.mkdtemp()
jobs.DB, lists.DB, agenda.DB = (os.path.join(tmp, n) for n in ("jobs.sqlite3", "lists.sqlite3", "agenda.sqlite3"))
T = [datetime(2026, 11, 12, 8, 0, tzinfo=jobs.TZ).timestamp()]   # a Thursday
class Clock:
    time = staticmethod(lambda: T[0]); sleep = staticmethod(lambda s: None)
jobs.time = debrief.time = Clock
jobs.now = lambda: datetime.fromtimestamp(T[0], jobs.TZ)
agenda.today = lambda: jobs.now().date()
def at(hhmm, day=None):
    n = jobs.now(); T[0] = n.replace(day=day or n.day, hour=int(hhmm[:2]), minute=int(hhmm[3:])).timestamp()
POS = [{"lat": 40.4, "lon": 49.8, "acc": 20, "home": False}]
jobs.where = lambda: POS[0]
sent, edits = [], []
def fake_send(text, chat_id=None, buttons=None):
    sent.append({"text": text, "buttons": buttons, "message_id": len(sent) + 100}); return sent[-1]
telegram.send, telegram._call, telegram.settings, telegram.ready = fake_send, (lambda m, **k: edits.append((m, k)) or {}), lambda: {"chat_id": 1}, lambda: True
def label(m): return [b["text"] for row in m["buttons"] or [] for b in row]
def tap(m): debrief.on_button(m["buttons"][0][0]["callback_data"], "Alex", m["message_id"])
def worked(job, start, end, day=None):
    at(start, day); a = T[0]; at(end, day)
    with jobs._db() as c: c.execute("INSERT INTO visits(job,start,end,auto) VALUES(?,?,?,1)", (job["id"], a, T[0]))

nora, george = jobs.create("Nora's house"), jobs.create("George's roof")

scenario("when it's asked")
worked(nora, "09:00", "12:33")
at("13:00"); POS[0]["home"] = True; debrief.tick()
check("home for lunch: not yet", sent == [], sent)
at("17:30"); POS[0]["home"] = False; debrief.tick()
check("not home yet: not yet", sent == [], sent)
POS[0]["home"] = True; debrief.tick()
check("home: the first question", len(sent) == 1 and sent[0]["text"].startswith("🧰 Nora's house: 3 hours 33 today. What did you do there?") and label(sent[0]) == ["Skip"], sent)
debrief.tick(); check("asked once", len(sent) == 1)

scenario("three answers")
check("another command still works meanwhile", telegram.handle_text("add bread", "Alex", 1) == "Added bread to shopping.")
debrief.on_text("took the old tiles off, the wall behind is damp", "Alex")
check("a note on the job, then what's next", jobs.notes(nora)[0]["text"] == "Took the old tiles off, the wall behind is damp" and sent[-1]["text"].startswith("Noted. What's next at Nora's house, and when?") and label(sent[-1]) == ["Nothing planned"], sent[-1])
debrief.on_text("tile the bathroom on Monday at 9", "Alex")
ev = agenda.events(agenda.today(), 7)
check("on the calendar", [(e["title"], e["day"], e["time"]) for e in ev] == [("Nora's house: tile the bathroom", "2026-11-16", "09:00")], ev)
check("says so, then what to buy", sent[-1]["text"].startswith("On the calendar on Monday at 9am. Anything to buy for it?"), sent[-1])
debrief.on_text("adhesive, grout and spacers", "Alex")
check("on the shopping list", [i["text"] for i in lists.items("shopping")] == ["bread", "adhesive", "grout", "spacers"], lists.items("shopping"))
check("the summary", sent[-1]["text"] == "🧰 Nora's house, done for today: noted · Monday at 9am: Tile the bathroom · 🛒 adhesive, grout and spacers.", sent[-1]["text"])
check("the job has it all", [n["text"] for n in jobs.notes(nora)][::-1] == ["Took the old tiles off, the wall behind is damp", "Next: tile the bathroom on Monday at 9", "To buy: adhesive, grout, spacers"], jobs.notes(nora))
n = len(sent); debrief.tick()
check("not asked again", len(sent) == n and not debrief.on_text("anything", "Alex"))

scenario("skips, no day, late, two sites")
worked(nora, "09:00", "11:00", day=13); worked(george, "12:00", "16:00", day=13)
at("19:00", day=13); POS[0]["home"] = False; debrief.tick()
check("not home at 19:00: waits", len(sent) == n)
at("20:00"); debrief.tick()
check("20:00: asked anyway, the longer stay first", sent[-1]["text"].startswith("🧰 George's roof: 4 hours today."), sent[-1])
tap(sent[-1]); check("Skip goes to the next question", sent[-1]["text"].startswith("What's next at George's roof"), sent[-1])
debrief.on_text("finish the flashing", "Alex")
check("no day: a note, not the calendar", sent[-1]["text"].startswith("Noted (no day in it, so it's not on the calendar). Anything to buy") and len(agenda.events(agenda.today(), 30)) == 1, sent[-1])
tap(sent[-2 if False else -1])
check("its summary, then the other site", sent[-2]["text"] == "🧰 George's roof, done for today: next: finish the flashing." and sent[-1]["text"].startswith("🧰 Nora's house: 2 hours today."), [m["text"] for m in sent[-2:]])
T[0] += 3600
check("an hour later, a stray message isn't an answer", not debrief.on_text("did you feed the dog", "Robin"))
check("but a reply to the question is", debrief.is_mine(sent[-1]["message_id"]) and debrief.on_text("grouted the kitchen", "Alex", replied=True))
tap(sent[-1]); tap(sent[-1])
check("closed", sent[-1]["text"] == "🧰 Nora's house, done for today: noted.", sent[-1]["text"])
check("/debrief with nothing left", debrief.on_command("/debrief").startswith("No time on a job today."), debrief.on_command("/debrief"))
check("/debrief Nora asks anyway", debrief.on_command("/debrief Nora") == "" and "What did you do there?" in sent[-1]["text"], sent[-1])
tap(sent[-1]); tap(sent[-1]); tap(sent[-1])
check("all skipped", sent[-1]["text"] == "🧰 Nora's house: nothing to keep today. See you tomorrow.", sent[-1]["text"])

scenario("Sunday's hours")
at("17:59", day=15); n = len(sent); debrief.tick(); check("not before 18:00", len(sent) == n)
at("18:00"); debrief.tick()
w = sent[-1]["text"]
check("the week per job, with days and notes", w == "🧰 This week: 9 hours 33 on site\n• Nora's house: 5 hours 33 (Thu, Fri), 4 notes\n• George's roof: 4 hours (Fri), 1 note", w)
debrief.tick(); check("once", len(sent) == n + 1)
at("18:00", day=22); debrief.tick(); check("an empty week: nothing sent", len(sent) == n + 1, sent[-1])

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
