"""Fake-clock tests for automations/calendar_reminders.py: today's events on Telegram from MORNING_AT and said once
while Alex is home; a heads-up BEFORE_MINUTES before an event with a time (Telegram, and out loud when home and
not in quiet hours); nothing on an empty day; once only, even across a restart. Through the real engine, ctx,
HTTP client and taskd-api routers (agenda.py, autobridge.py) with a faked Home Assistant and Telegram.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_calendar_reminders
"""
import sys
from datetime import date
from automations.tests.fakes import World
import agenda

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

DAY = "2026-11-03"
def W(start="07:00", events=()):
    w = World("calendar_reminders.py", date=DAY, start=start)
    w.alerts = "telegram"
    for title, tm, rep in events: agenda.add(title, date.fromisoformat(DAY), tm, rep)
    w.dash.poll()
    return w
def msgs(w, text): return [m for m in w.telegram if text in m]
def said(w, text): return [s for s in w.said() if text in s]

scenario("an empty day: nothing at all")
w = W()
w.run_until("21:00", step=120)
check("no message", w.telegram == [], w.telegram)
check("nothing said", w.said() == [], w.said())
w.cleanup()

scenario("a day with events, Alex home: the list at 08:00, said once")
w = W(events=[("Dentist", "15:00", ""), ("Call the bank", None, ""), ("Yoga", "19:00", "weekly")])
w.run_until("07:58", step=60)
check("nothing before 08:00", msgs(w, "Today") == [] and w.said() == [], (w.telegram, w.said()))
w.run_until("08:02", step=60)
check("one Telegram message with the day's events", len(msgs(w, "📅 Today")) == 1, w.telegram)
check("in order, with times", "• Call the bank" in w.telegram[0] and "• 15:00 Dentist" in w.telegram[0] and "• 19:00 Yoga" in w.telegram[0], w.telegram)
check("said once Alex's home", said(w, "on the calendar today") == ["Alex, on the calendar today: Call the bank, Dentist at 3pm, Yoga at 7pm."], w.said())
w.run_until("13:59", step=120)
check("no heads-up before 14:00", msgs(w, "⏰") == [], w.telegram)
w.run_until("14:01", step=60)
check("an hour before the dentist: Telegram", msgs(w, "⏰ Dentist in an hour, at 15:00.") != [], w.telegram)
check("... and said", said(w, "Dentist in an hour") == ["Alex, Dentist in an hour, at 3pm."], w.said())
w.run_until("21:00", step=60)
check("each heads-up only once", (len(msgs(w, "⏰ Dentist")), len(msgs(w, "⏰ Yoga"))) == (1, 1), w.telegram)
check("the morning list only once", len(msgs(w, "📅 Today")) == 1, w.telegram)
check("no errors", w.errors() == [], w.errors())
w.cleanup()

scenario("Alex away all day: Telegram only; said on coming home")
w = W(events=[("Dentist", "15:00", "")])
w.home = []
w.run_until("17:00", step=120)
check("morning list and heads-up sent", (len(msgs(w, "📅 Today")), len(msgs(w, "⏰ Dentist"))) == (1, 1), w.telegram)
check("nothing said while away", w.said() == [], w.said())
w.home = ["Alex"]
w.run_until("17:05", step=60)
check("the day's list said on coming home", len(said(w, "on the calendar today")) == 1, w.said())
w.cleanup()

scenario("an event added 20 minutes before: heads-up with the real time left")
w = W(start="16:00")
w.run_until("16:30", step=120)
agenda.add("Pick up Robin", date.fromisoformat(DAY), "16:50", "")
w.run_until("16:33", step=60)
check("'in N minutes'", any("Pick up Robin in" in m and "minutes, at 16:50" in m for m in w.telegram), w.telegram)
w.cleanup()

scenario("restart in the middle of the day: nothing repeated")
w = W(events=[("Dentist", "15:00", "")])
w.run_until("14:10", step=120)
w.start_engine()
w.run_until("16:00", step=120)
check("still one list and one heads-up", (len(msgs(w, "📅 Today")), len(msgs(w, "⏰ Dentist"))) == (1, 1), w.telegram)
w.cleanup()

scenario("a late event: Telegram heads-up, but nothing said in quiet hours")
w = W(start="21:00", events=[("Night train", "23:00", "")])
w.run_until("22:30", step=120)
check("the heads-up went to Telegram", len(msgs(w, "⏰ Night train")) == 1, w.telegram)
check("not said after 22:00", said(w, "Night train in") == [], w.said())
w.cleanup()

scenario("a reminder with a time: told at that time, not an hour before")
w = W(start="09:00")
agenda.add("Call George", date.fromisoformat(DAY), "17:00", "", remind=True)
w.run_until("16:58", step=60)
check("nothing before its time", msgs(w, "George") == [m for m in msgs(w, "George") if "Today" in m] and said(w, "a reminder") == [], (w.telegram, w.said()))
w.run_until("17:02", step=60)
check("one Telegram reminder at 17:00", len(msgs(w, "Reminder: Call George")) == 1, w.telegram)
check("said, Alex being home", said(w, "a reminder") == ["Alex, a reminder: Call George."], w.said())
w.run_until("18:30", step=60)
check("once only", len(msgs(w, "Reminder:")) == 1 and len(said(w, "a reminder")) == 1, (w.telegram, w.said()))
check("no 'in an hour' heads-up for it", msgs(w, "⏰") == [], w.telegram)
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
