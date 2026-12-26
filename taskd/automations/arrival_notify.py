# Arrival notification: the moment someone in PEOPLE arrives home, everyone else in PEOPLE gets a phone
# notification right away -- straight from Home Assistant's own presence, no camera or motion involved.
#
# This is independent of welcome_home.py (which only speaks on the dashboard, and needs a camera sighting
# first): this file doesn't touch welcome_home.py, and welcome_home's own NOTIFY_OTHERS stays False by
# default, so the two never both text the same arrival.
#
# Test without waiting for a real arrival: cli test arrival_notify --simulate-arrive Alex
# Test that notifications actually arrive, without leaving the house: Run now (sends a test notification to
# everyone in PEOPLE except the first).

from automations import on_presence, on_demand, OWNER, PARTNER

META = {
    "id": "arrival_notify",
    "name": "Arrival notification",
    "enabled": True,
    "description": "Texts everyone else in PEOPLE the moment someone arrives home (no camera needed).",
}

PEOPLE = [OWNER, PARTNER]        # Home Assistant names; an arrival/leave from anyone else is ignored
MIN_AWAY_MINUTES = 10           # ignore GPS flapping: only notify if they were away at least this long
COOLDOWN_MINUTES = 30           # don't notify again about the same person (arrive or leave) within this long
NOTIFY_ON_LEAVE = False         # True = also send "<name> left" the same way, when they leave
NOTIFY_IN_QUIET_HOURS = True    # ctx.notify() itself isn't silenced in quiet hours (it's a phone, not the
                                 # dashboard) -- set this to False here if you don't want arrival texts 22:00-07:00


def _same(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return bool(a and b) and (a == b or a.split()[0] == b.split()[0])

def _canonical(who):
    return next((p for p in PEOPLE if _same(p, who)), None)

def _key(name):
    return name.strip().lower().split()[0]

def _hhmm(ctx):
    return ctx.now().strftime("%H:%M")

def _notify_others(ctx, name, verb):
    """Text every other PEOPLE about `name` arriving/leaving. One ctx.log line per person: who was notified
    and whether Home Assistant actually delivered it (the HTTP status or error is in the action log right
    alongside this, via ctx.notify's own result -- never a secret, never the token)."""
    if not NOTIFY_IN_QUIET_HOURS and ctx.quiet_hours():
        ctx.log(f"{name} {verb}: skipped: quiet hours (NOTIFY_IN_QUIET_HOURS = False)")
        return
    text = f"{name} {verb} ({_hhmm(ctx)})"
    for other in PEOPLE:
        if _same(other, name):
            continue              # never notify someone about themselves
        ok = ctx.notify(other, text, tag=f"arrival:{_key(name)}")   # same tag each time: replaces the last one, doesn't pile up
        ctx.log(f"{name} {verb}: notified {other}: {'ok' if ok else 'failed'}")


@on_presence("anyone", "leave")
def left(ctx):
    who = ctx.event["who"]
    name = _canonical(who)
    if not name:
        return
    key = _key(name)
    now = ctx.now().timestamp()
    ctx.state[f"away:{key}"] = now   # read by arrived() below for the flapping guard
    if not NOTIFY_ON_LEAVE:
        return
    last = ctx.state.get(f"notified_leave:{key}")
    if last is not None and now - last < COOLDOWN_MINUTES * 60:
        ctx.log(f"{name} left: notified {round((now - last) / 60, 1)} min ago already (cooldown {COOLDOWN_MINUTES}m): skipped")
        return
    _notify_others(ctx, name, "left")
    ctx.state[f"notified_leave:{key}"] = now


@on_presence("anyone", "arrive")
def arrived(ctx):
    who = ctx.event["who"]
    name = _canonical(who)
    if not name:
        ctx.log(f"{who} arrived: not in PEOPLE, ignored")
        return
    key = _key(name)
    now = ctx.now().timestamp()

    away_since = ctx.state.get(f"away:{key}")
    if away_since is not None and now - away_since < MIN_AWAY_MINUTES * 60:
        ctx.log(f"{name} arrived: only away {round((now - away_since) / 60, 1)} min (< {MIN_AWAY_MINUTES}): ignored as flapping")
        return

    last = ctx.state.get(f"notified_arrive:{key}")
    if last is not None and now - last < COOLDOWN_MINUTES * 60:
        ctx.log(f"{name} arrived: notified {round((now - last) / 60, 1)} min ago already (cooldown {COOLDOWN_MINUTES}m): skipped")
        return

    _notify_others(ctx, name, "is home")
    ctx.state[f"notified_arrive:{key}"] = now


@on_demand
def demo(ctx):
    """'Run now': sends a test notification ("Test from <name>", see persona.py) to everyone in PEOPLE except
    the first, so delivery can be checked without leaving the house or waiting for a real arrival."""
    if len(PEOPLE) < 2:
        ctx.toast("Add at least 2 people to PEOPLE first")
        return
    for other in PEOPLE[1:]:
        ok = ctx.notify(other, f"Test from {ctx.assistant_name}", tag=f"arrival:test:{_key(other)}")
        ctx.log(f"test: notified {other}: {'ok' if ok else 'failed'}")
    ctx.toast(f"Sent a test notification to {', '.join(PEOPLE[1:])}")
