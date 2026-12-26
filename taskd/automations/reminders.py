# Batch reminders (kombucha): once a batch is ready, a Telegram message every day and Karu says it out loud when
# The owner is home -- until the owner says the next batch is made ("I made kombucha", "/kombucha done"), which starts the
# countdown again. The dates live in taskd-api (reminders.py); this file only does the reminding.
#
# Try it:   ~/karu/venv/bin/python -m automations.cli test reminders --at 10:05
from automations import every, on_demand, OWNER

META = {
    "id": "reminders",
    "name": "Kombucha reminder",
    "enabled": True,
    "description": "When the kombucha is ready (13 days after you made it): a Telegram message every day, and Karu tells you when you're home, until you say you made the next batch.",
}

# Settings (the home time zone, 24-hour clock)
WHO = OWNER                 # who is reminded (Telegram/phone), and whose being home lets Karu say it
MESSAGE_FROM = "10:00"      # the daily Telegram message goes out at or after this time
SAY_FROM = "09:00"          # Karu says it once a day, when WHO is home, between these times
SAY_UNTIL = "21:30"
CHECK_EVERY = 120           # seconds: how soon after coming home Karu says it


def _day(iso):
    y, m, d = (int(x) for x in iso.split("-"))
    months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    return f"{d} {months[m - 1]}"


def message(r):
    n = r["name"]
    return (f"🍵 Your {n} has been fermenting {r['days']} days, since {_day(r['started'])}: time to bottle it.\n"
            f"When you've made the next batch, send /{r['key']} done (or /{r['key']} stop if there's no next one).")


def spoken(r):
    return (f"{WHO}, your {r['name']} has been fermenting for {r['days']} days. It's ready to bottle. "
            f"Tell me when you've made the next batch.")


def remind(ctx, force=False):
    hhmm = ctx.now().strftime("%H:%M")
    today = ctx.now().date().isoformat()
    for r in ctx.reminders.due():
        key = r["key"]
        if (force or hhmm >= MESSAGE_FROM) and (force or ctx.state.get("sent:" + key) != today):
            if ctx.notify(WHO, message(r), tag="reminder:" + key):
                ctx.state["sent:" + key] = today
        home = ctx.people.is_home(WHO)
        if (force or (SAY_FROM <= hhmm < SAY_UNTIL and home)) and (force or ctx.state.get("said:" + key) != today):
            if ctx.say(spoken(r)):
                ctx.state["said:" + key] = today


@every(CHECK_EVERY)
def check(ctx):
    remind(ctx)


@on_demand
def now(ctx):
    """Run now: remind about whatever is due right away (to try it); says so when nothing is due."""
    due = ctx.reminders.due()
    if not due:
        going = [r for r in ctx.reminders.all() if r["started"]]
        ctx.toast("Nothing due: " + ("; ".join(f"{r['name']} ready on {_day(r['due_on'])}" for r in going) or "no batch going"))
        return
    remind(ctx, force=True)
