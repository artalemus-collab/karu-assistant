"""Fake-clock tests for automations/reminders.py (kombucha): nothing before day 13; from then a Telegram message
once a day from MESSAGE_FROM, and Karu says it once a day while Alex is home (SAY_FROM..SAY_UNTIL) -- including when
Alex comes home later; every day until "I made kombucha" starts the next countdown; "/kombucha stop" ends it.
Through the real engine, ctx, HTTP client and taskd-api routers (reminders.py, autobridge.py), with a faked Home
Assistant and Telegram (see fakes.py). Nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python -m automations.tests.test_reminders
"""
import sys
from datetime import date
from automations.tests.fakes import World
import reminders, telegram

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

def W(started=None, start="08:00", day="2026-11-13"):
    w = World("reminders.py", date=day, start=start)
    w.alerts = "telegram"          # like the real settings: alerts go to the Telegram group
    if started: reminders.made("kombucha", "test", on=date.fromisoformat(started))
    w.dash.poll()
    return w
def kombucha_msgs(w): return [m for m in w.telegram if "kombucha" in m]
def kombucha_said(w): return [s for s in w.said() if "kombucha" in s]

scenario("no batch going: nothing at all")
w = W()
w.run_until("21:00", step=60)
check("no Telegram message", kombucha_msgs(w) == [], w.telegram)
check("nothing said", kombucha_said(w) == [], w.said())
w.cleanup()

scenario("day 12: not yet")
w = W(started="2026-11-01")          # 2026-11-13 is day 12
w.run_until("21:00", step=60)
check("no Telegram message on day 12", kombucha_msgs(w) == [], w.telegram)
check("nothing said on day 12", kombucha_said(w) == [], w.said())
w.cleanup()

scenario("day 13, Alex home all day: one message from 10:00, said once")
w = W(started="2026-10-31")          # 2026-11-13 is day 13
w.run_until("09:58", step=60)
check("Karu says it once Alex's home in the morning (from 09:00)", len(kombucha_said(w)) == 1, w.said())
check("no Telegram message before 10:00", kombucha_msgs(w) == [], w.telegram)
w.run_until("10:03", step=60)
check("one Telegram message just after 10:00", len(kombucha_msgs(w)) == 1, w.telegram)
check("it says how long and how to answer", "13 days" in w.telegram[0] and "/kombucha done" in w.telegram[0], w.telegram)
w.run_until("21:59", step=120)
check("still only one message and one spoken reminder that day", (len(kombucha_msgs(w)), len(kombucha_said(w))) == (1, 1),
      (w.telegram, w.said()))
check("no errors", w.errors() == [], w.errors())
w.cleanup()

scenario("Alex away, comes home at 18:30: Telegram in the morning, said on arrival")
w = W(started="2026-10-31")
w.home = []
w.run_until("18:30", step=60)
check("Telegram message went out anyway", len(kombucha_msgs(w)) == 1, w.telegram)
check("nothing said while Alex's away", kombucha_said(w) == [], w.said())
w.home = ["Alex"]
w.run_until("18:35", step=30)
check("said within a few minutes of coming home", len(kombucha_said(w)) == 1, w.said())
w.cleanup()

scenario("home only after 21:30 (and quiet hours): no voice that day, Telegram still sent")
w = W(started="2026-10-31")
w.home = []
w.run_until("21:40", step=120)
w.home = ["Alex"]
w.run_until("23:30", step=120)
check("not said late in the evening", kombucha_said(w) == [], w.said())
check("the Telegram message was sent", len(kombucha_msgs(w)) == 1, w.telegram)
w.cleanup()

scenario("every day until made again; 'I made kombucha' stops it and restarts the countdown")
w = W(started="2026-10-31")
w.run_until("12:00", step=120)
w.next_day("09:30"); w.run_until("12:00", step=120)
check("day 14 also reminded (2 messages, said twice in total)", (len(kombucha_msgs(w)), len(kombucha_said(w))) == (2, 2),
      (w.telegram, w.said()))
check("day 14 message says 14 days", "14 days" in w.telegram[-1], w.telegram[-1])
reply = telegram.handle_text("/kombucha done", "Alex")
check("the Telegram reply gives the next date", reply and "27 November" in reply, reply)
w.next_day("09:30"); w.run_until("21:00", step=120)
check("no reminder the day after making the next batch", (len(kombucha_msgs(w)), len(kombucha_said(w))) == (2, 2),
      (w.telegram, w.said()))
check("the new batch is due 13 days later", reminders.status("kombucha")["due_on"] == "2026-11-27", reminders.status("kombucha"))
w.cleanup()

scenario("'/kombucha stop': no more reminders")
w = W(started="2026-10-31")
w.run_until("12:00", step=120)
telegram.handle_text("/kombucha stop", "Alex")
w.next_day("09:30"); w.run_until("21:00", step=120)
check("nothing the next day", len(kombucha_msgs(w)) == 1 and len(kombucha_said(w)) == 1, (w.telegram, w.said()))
w.cleanup()

scenario("a restart in the middle of the day doesn't repeat the reminder")
w = W(started="2026-10-31")
w.run_until("12:00", step=120)
w.start_engine()
w.run_until("20:00", step=120)
check("still one message and one spoken reminder", (len(kombucha_msgs(w)), len(kombucha_said(w))) == (1, 1), (w.telegram, w.said()))
w.cleanup()

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
