# Calendar reminders: today's events on Telegram in the morning and said out loud once the owner is home, and a heads-up
# an hour before anything with a time (Telegram, and out loud when home). The events come from the household calendar
# (agenda.py: "add dentist on tuesday at 3pm to the calendar", /cal in Telegram, the dashboard's month view).
# A reminder ("remind me at 5 to call George") is an event marked remind: in the day's list like the rest, and told at
# its own time, not an hour before.
#
# Try it:   ~/karu/venv/bin/python -m automations.cli test calendar_reminders --at 08:05
from automations import every, on_demand, OWNER

META = {
    "id": "calendar_reminders",
    "name": "Calendar reminders",
    "enabled": True,
    "description": "Today's events on Telegram at 08:00 and said when you're home, and a reminder an hour before anything with a time.",
}

# Settings (the home time zone, 24-hour clock)
WHO = OWNER                 # who gets the messages, and whose being home lets Karu say them
MORNING_AT = "08:00"        # today's events go out on Telegram at or after this time
SAY_FROM = "08:00"          # Karu says today's events once a day, when WHO is home, between these times
SAY_UNTIL = "21:30"
BEFORE_MINUTES = 60         # the heads-up before an event with a time
CHECK_EVERY = 60            # seconds
REMIND_LATE = 45            # a reminder ("remind me at 5 to ...") is told at its time, and no later than this many minutes after


def spoken_time(hhmm):
    h, m = int(hhmm[:2]), int(hhmm[3:])
    return f"{h % 12 or 12}{':%02d' % m if m else ''}{'am' if h < 12 else 'pm'}"


def todays(ctx):
    return [e for e in ctx.calendar.events() if e["kind"] == "event"]   # batch reminders have their own automation


def summary(evs):
    return ", ".join(e["title"] + (f" at {spoken_time(e['time'])}" if e["time"] else "") for e in evs)


def morning(ctx, evs, today, force=False):
    hhmm = ctx.now().strftime("%H:%M")
    if (force or hhmm >= MORNING_AT) and (force or ctx.state.get("sent") != today):
        lines = "\n".join(f"• {e['time'] + ' ' if e['time'] else ''}{e['title']}" for e in evs)
        if ctx.notify(WHO, f"📅 Today\n{lines}", tag="calendar:today"):
            ctx.state["sent"] = today
    if (force or (SAY_FROM <= hhmm < SAY_UNTIL and ctx.people.is_home(WHO))) and (force or ctx.state.get("said") != today):
        if ctx.say(f"{WHO}, on the calendar today: {summary(evs)}."):
            ctx.state["said"] = today


def soon(ctx, evs, today):
    now = ctx.now()
    mins_now = now.hour * 60 + now.minute
    done = ctx.state.get("soon") or {}
    done = {k: v for k, v in done.items() if v == today}   # forget earlier days
    for e in evs:
        if not e["time"]: continue
        left = int(e["time"][:2]) * 60 + int(e["time"][3:]) - mins_now
        key = f"{e['id']}:{e['day']}"
        if e.get("remind"):   # "remind me at 5 to call George": told at 5 (or, the engine having been down, up to REMIND_LATE after)
            if not -REMIND_LATE <= left <= 0 or key in done: continue
            sent = ctx.notify(WHO, f"🔔 Reminder: {e['title']}", tag=f"calendar:{e['id']}")
            said = ctx.people.is_home(WHO) and not ctx.quiet_hours() and ctx.say(f"{WHO}, a reminder: {e['title']}.")
            if sent or said: done[key] = today
            continue
        if not 0 < left <= BEFORE_MINUTES or key in done: continue
        when = "in an hour" if left > 50 else f"in {left} minutes"
        sent = ctx.notify(WHO, f"⏰ {e['title']} {when}, at {e['time']}.", tag=f"calendar:{e['id']}")
        said = ctx.people.is_home(WHO) and not ctx.quiet_hours() and ctx.say(f"{WHO}, {e['title']} {when}, at {spoken_time(e['time'])}.")
        if sent or said: done[key] = today
    ctx.state["soon"] = done


@every(CHECK_EVERY)
def check(ctx):
    evs = todays(ctx)
    if not evs: return
    today = ctx.now().date().isoformat()
    morning(ctx, evs, today)
    soon(ctx, evs, today)


@on_demand
def now(ctx):
    """Run now: today's events right away, on Telegram and out loud (to try it)."""
    evs = todays(ctx)
    if not evs:
        ctx.toast("Nothing on the calendar today")
        return
    morning(ctx, evs, ctx.now().date().isoformat(), force=True)
