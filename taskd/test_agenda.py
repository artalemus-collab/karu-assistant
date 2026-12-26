"""Tests for agenda.py (the household calendar): dates understood by code, the voice/chat and Telegram phrases,
repeats, batch reminders showing up, and the sentences Karu says. A temporary database; nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_agenda.py
"""
import os, sys, tempfile
from datetime import date
import agenda, reminders

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

tmp = tempfile.mkdtemp()
agenda.DB = os.path.join(tmp, "agenda.sqlite3"); reminders.FILE = os.path.join(tmp, "reminders.json")
T = date(2026, 10, 31)   # a Saturday
agenda.today = reminders.today = lambda: T

scenario("dates and times (today: Saturday 31 October 2026)")
for text, day, tm, rep, rest in [
    ("dentist on tuesday at 3pm", "2026-11-03", "15:00", "", "dentist"),
    ("dentist tuesday 15:30", "2026-11-03", "15:30", "", "dentist"),
    ("Robin's birthday on 12 march every year", "2027-03-12", None, "yearly", "Robin's birthday"),
    ("yoga every monday at 7pm", "2026-11-02", "19:00", "weekly", "yoga"),
    ("pay rent every month on the 1st", "2026-11-01", None, "monthly", "pay rent"),
    ("call mom tomorrow", "2026-11-01", None, "", "call mom"),
    ("dinner with Nora on 5/11 at 20h", "2026-11-05", "20:00", "", "dinner with Nora"),
    ("dinner today at 8", "2026-10-31", "20:00", "", "dinner"),
    ("meeting at 8 tomorrow", "2026-11-01", "08:00", "", "meeting"),
    ("meeting next friday at 10am", "2026-11-06", "10:00", "", "meeting"),
    ("next saturday party", "2026-11-07", None, "", "party"),
    ("haircut in 3 days", "2026-11-03", None, "", "haircut"),
    ("in two weeks: renew passport", "2026-11-14", None, "", "renew passport"),
    ("vet on November 14th at 9:30", "2026-11-14", "09:30", "", "vet"),
    ("dentist on Tuesday 2 December at 11:15", "2026-12-02", "11:15", "", "dentist"),
    ("concert 21 Nov 2026 at 9pm", "2026-11-21", "21:00", "", "concert"),
    ("book flights the 20th", "2026-11-20", None, "", "book flights"),
    ("lunch on saturday at noon", "2026-10-31", "12:00", "", "lunch"),
    ("Work next week Monday", "2026-11-02", None, "", "Work"),   # the brain's what + when, as it really came in
]:
    w = agenda.parse_when(text, T)
    got = (w["day"] and w["day"].isoformat(), w["time"], w["repeat"], w["rest"].lower())
    check(f"{text!r}", got == (day, tm, rep, rest.lower()), got)
check("no day at all -> None", agenda.parse_when("dentist", T)["day"] is None)
check("an impossible date (31/02) -> None", agenda.parse_when("x on 31/02", T)["day"] is None)

scenario("phrases")
for text, want in [
    ("add dentist on tuesday at 3pm to the calendar", {"action": "add", "text": "dentist on tuesday at 3pm"}),
    ("Karu, put Robin's birthday on 12 march every year in the calendar", {"action": "add", "text": "Robin's birthday on 12 march every year"}),
    ("add to the calendar: yoga every monday at 7pm", {"action": "add", "text": "yoga every monday at 7pm"}),
    ("/cal vet friday 9:30", {"action": "add", "text": "vet friday 9:30"}),
    ("remove the dentist from the calendar", {"action": "remove", "text": "the dentist"}),
    ("/cal del dentist", {"action": "remove", "text": "dentist"}),
    ("can you show me the calendar", {"action": "show"}),
    ("/cal", {"action": "show"}),
    ("what's on today", {"action": "read", "span": "today"}),
    ("what do I have tomorrow?", {"action": "read", "span": "tomorrow"}),
    ("anything this weekend", {"action": "read", "span": "this weekend"}),
    ("what's on my agenda for next week", {"action": "read", "span": "next week"}),
    ("add milk to the shopping list", None), ("calendar girl by neil sedaka", None), ("play some reggae", None),
]:
    check(f"{text!r} -> {want}", agenda.parse(text) == want, agenda.parse(text))

scenario("add, read, remove")
check("add says when", agenda.run(agenda.parse("add dentist on tuesday at 3pm to the calendar")) == "Added Dentist on Tuesday at 3pm.")
check("tomorrow without 'on'", agenda.run(agenda.parse("add dinner with Nora tomorrow at 8pm to the calendar")) == "Added Dinner with Nora tomorrow at 8pm.")
check("a repeat says so", agenda.run(agenda.parse("add yoga every monday at 7pm to the calendar")) == "Added Yoga on Monday at 7pm every week.")
check("no day: asks when", agenda.run(agenda.parse("add something to the calendar")).startswith("When is something?"))
check("what's on tomorrow", agenda.run(agenda.parse("what's on tomorrow")) == "Tomorrow: Dinner with Nora at 8pm.", agenda.run(agenda.parse("what's on tomorrow")))
check("a free day", agenda.run(agenda.parse("what's on today")) == "Nothing on the calendar today.")
week = agenda.run(agenda.parse("what's on this week"))
check("this week, in order", week == "Tomorrow: Dinner with Nora at 8pm. Monday: Yoga at 7pm. Tuesday: Dentist at 3pm.", week)
yoga = [e["day"] for e in agenda.events(T, 31) if e["title"] == "Yoga"]
check("weekly repeats every Monday", yoga == ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"], yoga)
check("remove one", agenda.run(agenda.parse("remove the dentist from the calendar")) == "Removed Dentist on Tuesday.")
check("remove a repeating one says all", "all of them" in agenda.run(agenda.parse("/cal del yoga")))
check("remove something that isn't there", agenda.run(agenda.parse("remove the moon from the calendar")).startswith("I couldn't find"))

scenario("yearly and monthly")
agenda.add("Robin's birthday", date(2026, 3, 12), None, "yearly")
check("a yearly event comes back next year", [e["day"] for e in agenda.events(date(2027, 3, 1), 30) if "birthday" in e["title"]] == ["2027-03-12"])
agenda.add("Rent", date(2026, 1, 31), None, "monthly")
rent = [e["day"] for e in agenda.events(date(2026, 11, 1), 92) if e["title"] == "Rent"]
check("monthly on the 31st falls on the last day of shorter months", rent == ["2026-11-30", "2026-12-31", "2027-01-31"], rent)

scenario("batch reminders show up")
reminders.made("kombucha", "test", on=date(2026, 10, 25))
k = [e for e in agenda.events(T, 14) if e["kind"] == "reminder"]
check("kombucha ready on its day", [(e["day"], e["title"]) for e in k] == [("2026-11-07", "Kombucha ready")], k)

scenario("Telegram")
tg = agenda.handle_text("/cal")
check("/cal lists the next two weeks by day", tg.startswith("📅 Next two weeks") and "Tomorrow\n• 20:00 Dinner with Nora" in tg and "Saturday 7 November" in tg, tg)
check("cal: adds", agenda.handle_text("cal: vet friday 9:30", "Alex") == "Added Vet on Friday at 9:30am.")
check("ordinary chat is left alone", agenda.handle_text("see you tomorrow") is None)

scenario("reminders (now: Saturday 31 October 2026, 14:00)")
from datetime import datetime
agenda.now = lambda: datetime(2026, 10, 31, 14, 0, tzinfo=agenda.TZ)
for text, want, say in [
    ("remind me to call my brother tomorrow", "call my brother on 2026-11-01", "I'll remind you tomorrow: Call my brother."),
    ("Hey Karu, can you remind me to call George at 5", "call George on 2026-10-31 at 17:00", "I'll remind you today at 5pm: Call George."),
    ("remind me at 9 to take the bins out", "take the bins out on 2026-11-01 at 09:00", "I'll remind you tomorrow at 9am: Take the bins out."),
    ("remind me in 20 minutes to check the glue", "check the glue on 2026-10-31 at 14:20", "I'll remind you today at 2:20pm: Check the glue."),
    ("remind me to send the quote", "send the quote on 2026-11-01", "I'll remind you tomorrow: Send the quote."),
    ("The kombucha has been done, can you put a reminder to do it again in 2 weeks", "kombucha again on 2026-11-14", "I'll remind you on Saturday 14 November: Kombucha again."),
    ("don't let me forget to pay Nora on Monday", "pay Nora on 2026-11-02", "I'll remind you on Monday: Pay Nora."),
    ("remind me every monday to water the plants", "water the plants on 2026-11-02 every week", "I'll remind you on Monday, and every week: Water the plants."),
]:
    p = agenda.parse(text) or {}
    check(f"{text!r}", p.get("remind") and p.get("text") == want, p)
    got = agenda.run(p, "test") if p else ""
    check(f"   says {say!r}", got == say, got)
check("a reminder is marked in the events", [e["remind"] for e in agenda.events(T, 2) if e["title"] == "Call George"] == [True])
check("an ordinary event isn't", not any(e.get("remind") for e in agenda.events(T, 30) if e["title"] == "Vet"))
for text in ["you remind me of my brother", "remind me what's on tomorrow", "she said to remind me tomorrow", "that reminds me of a story"]:
    check(f"not a reminder: {text!r}", not (agenda.parse(text) or {}).get("remind"), agenda.parse(text))

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
