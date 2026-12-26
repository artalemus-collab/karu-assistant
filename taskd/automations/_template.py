# =====================================================================================
#  COPY ME.  This file is a template; the engine ignores it because its name starts with _.
#
#  To make a new automation:
#    1. cp automations/_template.py automations/my_thing.py      (lowercase, no spaces)
#    2. Change META below (at least the id: make it the same as the file name).
#    3. Keep the handlers you need, delete the rest.
#    4. Save. The engine loads it within 2 seconds; no restart needed.
#    5. Try it without side effects:
#         ~/karu/venv/bin/python -m automations.cli test my_thing --at 08:00 --simulate-motion
#
#  Full reference: automations/README.md
# =====================================================================================

# Only import from this list: automations, datetime, time, random, math, re, json, zoneinfo.
# Everything that reaches the outside world (speaking, the camera, music, phones) goes through ctx.
from automations import on_time, on_motion, on_presence, on_near_home, every, on_demand

# -------------------------------------------------------------------------------------
# META: who this automation is. Shown in the dashboard and the app.
#   id          lowercase letters, digits and _ ; use the file name (my_thing.py -> "my_thing")
#   name        a short human name
#   enabled     False = loaded and shown, but never runs on its own (Run now still works)
#   description one sentence: what it does
# -------------------------------------------------------------------------------------
META = {
    "id": "template",
    "name": "Template",
    "enabled": True,
    "description": "Says hello at 08:00 and on the first motion of the morning.",
}

# -------------------------------------------------------------------------------------
# Settings. Keep the numbers and texts you may want to change up here, in CAPITALS,
# so you never have to read the code below to adjust them.
# -------------------------------------------------------------------------------------
GREETING = "Good morning{name}!"   # {name} is filled in below (", the owner" or nothing)
MORNING_FROM = "06:00"
MORNING_UNTIL = "11:00"


# -------------------------------------------------------------------------------------
# A handler is a plain function with ONE argument: ctx.
# The decorator line above it says WHEN it runs. A function may have several decorators.
# All times are the home time zone.
# -------------------------------------------------------------------------------------

@on_time("08:00", days="daily")          # days: "daily", "weekdays", "weekends" or "mon,wed,fri"
def at_eight(ctx):
    # ctx.people.home() -> names of people at home right now, e.g. ["Alex"]
    home = ctx.people.home()
    if not home:
        ctx.log("Nobody home, nothing to say")   # ctx.log writes a line into the run log
        return                                    # returning early is fine

    # ctx.say speaks on the dashboard (Piper voice, music ducks).
    # It returns True when it was sent, False when skipped (quiet hours 22:00-07:00, no dashboard, hourly limit).
    ctx.say("It's eight o'clock.")


@on_motion                                 # the dashboard camera saw someone (sustained 1.5 s; at most every 10 s)
def first_motion(ctx):
    now = ctx.now()                        # a datetime in the home time zone
    hhmm = now.strftime("%H:%M")           # "07:42" -- strings like this compare correctly with < and >
    if not (MORNING_FROM <= hhmm < MORNING_UNTIL):
        return                             # outside the window: do nothing (not logged, doesn't count)

    # once_per_day("key") is True the first time today and False after that, even across restarts.
    if not ctx.once_per_day("greeted"):
        return

    home = ctx.people.home()
    name = f", {home[0]}" if len(home) == 1 else ""   # use the name only when exactly one person is home
    ctx.dashboard.wake()                   # wake the screen; Karu gets excited
    ctx.say(GREETING.format(name=name))


@on_presence("anyone", "arrive")           # who: a Home Assistant name ("Alex") or "anyone"; "arrive" or "leave"
def someone_arrived(ctx):
    who = ctx.event["who"]                 # ctx.event tells you what triggered this run
    ctx.toast(f"Welcome home, {who}")      # a short message at the top of the dashboard


@on_demand                                 # what "Run now" in the dashboard/app and `cli run` do
def run_now(ctx):
    ctx.toast("The template automation works")
    # ctx.state remembers things between runs and restarts (anything JSON can hold)
    count = ctx.state.get("runs", 0) + 1
    ctx.state.set("runs", count)
    ctx.log(f"Run now used {count} times")


# More triggers you can use (see README.md):
#   @on_near_home("Alex", 2)   when the owner comes within 2 km of home (and isn't home yet)
#   @every(60)                every 60 seconds (minimum 10); quiet unless it does something
