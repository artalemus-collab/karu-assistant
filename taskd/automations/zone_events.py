# Zone events: whenever someone in PEOPLE enters or leaves ANY Home Assistant zone (not just home), everyone
# else in PEOPLE gets a phone notification, and -- if someone is home, the dashboard is connected, and it isn't
# quiet hours -- Flick also says it out loud. Uses @on_zone (automations/engine.py), which is more general than
# @on_presence: it fires for every zone a person's Home Assistant state can be, not just home/not-home.
#
# Arriving HOME is deliberately NOT announced here -- welcome_home.py and arrival_notify.py already handle
# that. Leaving home IS handled here, like any other zone.
#
# Test without waiting for a real zone change: cli test zone_events --simulate-zone "Robin:enter:Robin's work"
# Hear and see it right now: Run now (simulates "The partner arrived at work", bypassing cooldowns/quiet hours).

import re
from automations import on_zone, on_demand, OWNER, PARTNER

META = {
    "id": "zone_events",
    "name": "Zone events",
    "enabled": True,
    "description": "Notifies PEOPLE and announces on the dashboard when someone enters or leaves a Home Assistant zone (arriving home is handled elsewhere).",
}

PEOPLE = [OWNER, PARTNER]        # Home Assistant names; a zone change from anyone else is ignored

SPEAK = True                    # announce it out loud on the dashboard
NOTIFY = True                   # text everyone else in PEOPLE
NOTIFY_ON_ENTER = True           # (when NOTIFY is True) include entering a new zone
NOTIFY_ON_LEAVE = True           # (when NOTIFY is True) include leaving a zone

ZONE_LABELS = {f"{PARTNER}'s work": "work"}   # friendlier names used when SPEAKING (texts use the exact HA zone name)

MIN_STAY_MINUTES = 3            # a zone left again this soon after entering it is GPS flapping: the leave is ignored
COOLDOWN_MINUTES = 10           # per person AND zone: don't repeat the same announcement within this long

NOTIFY_IN_QUIET_HOURS = True     # texts are fine at night; set False to hold them until morning
SPEAK_IN_QUIET_HOURS = False     # the dashboard stays quiet 22:00-07:00 by default, like everything else that speaks

HOME = "home"                    # Home Assistant's own state value for the home zone
NOT_HOME = "not_home"            # ...and for "no recognized zone" -- not a real place, so never announced


def _same(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return bool(a and b) and (a == b or a.split()[0] == b.split()[0])

def _canonical(who):
    return next((p for p in PEOPLE if _same(p, who)), None)

def _key(name):
    return name.strip().lower().split()[0]

def _zkey(zone):
    """A zone name -> a safe fragment for a state key ("Robin's work" -> "robinswork")."""
    return re.sub(r"[^a-z0-9]+", "", (zone or "").strip().lower()) or "zone"

def _label(zone):
    return ZONE_LABELS.get(zone, zone)

def _text(name, zone, change):
    return f"{name} arrived at {zone}" if change == "enter" else f"{name} left {zone}"

VERB = {"enter": "entered", "leave": "left"}


def _handle(ctx, who, zone, change, force=False):
    """Shared by the real @on_zone handlers below and demo() (force=True: ignore the flapping guard, the
    cooldown and quiet hours, so Run now always produces a result)."""
    name = _canonical(who)
    if not name:
        return                              # not someone we track here
    zl = (zone or "").strip().lower()
    if change == "enter" and zl == HOME:
        ctx.log(f"{name} entered home: not announced here (welcome_home.py / arrival_notify.py already do)")
        return
    if zl == NOT_HOME:
        ctx.log(f"{name} {VERB[change]} {NOT_HOME}: not a real place, ignored")
        return

    key, zkey = _key(name), _zkey(zone)
    now = ctx.now().timestamp()

    if change == "enter":
        ctx.state[f"entered:{key}:{zkey}"] = now
    elif not force:
        entered = ctx.state.get(f"entered:{key}:{zkey}")
        if entered is not None and now - entered < MIN_STAY_MINUTES * 60:
            ctx.log(f"{name} left {zone} after only {round((now - entered) / 60, 1)} min (< {MIN_STAY_MINUTES}): ignored as flapping")
            return

    cd_key = f"said:{key}:{zkey}:{change}"
    if not force:
        last = ctx.state.get(cd_key)
        if last is not None and now - last < COOLDOWN_MINUTES * 60:
            ctx.log(f"{name} {VERB[change]} {zone}: already handled {round((now - last) / 60, 1)} min ago (cooldown {COOLDOWN_MINUTES}m): skipped")
            return
    ctx.state[cd_key] = now

    want_notify = NOTIFY and (NOTIFY_ON_ENTER if change == "enter" else NOTIFY_ON_LEAVE)
    notify_note = "off"
    if want_notify:
        if not force and not NOTIFY_IN_QUIET_HOURS and ctx.quiet_hours():
            notify_note = "skipped: quiet hours"
        else:
            text = _text(name, zone, change)
            results = [f"{other}:{'ok' if ctx.notify(other, text, tag=f'zone:{key}') else 'failed'}"
                       for other in PEOPLE if not _same(other, name)]
            notify_note = ", ".join(results) if results else "nobody else in PEOPLE"

    spoken = "off"
    if SPEAK:
        if not force and not SPEAK_IN_QUIET_HOURS and ctx.quiet_hours():
            spoken = "skipped: quiet hours"
        elif not ctx.people.home():
            spoken = "skipped: nobody home"
        else:
            spoken = "ok" if ctx.say(_text(name, _label(zone), change), ignore_quiet_hours=force) else "failed (dashboard not connected?)"
    ctx.log(f"{name} {VERB[change]} {zone}: notified [{notify_note}], spoken [{spoken}]")


@on_zone("anyone", "any", "enter")
def entered(ctx):
    _handle(ctx, ctx.event["who"], ctx.event["zone"], "enter")

@on_zone("anyone", "any", "leave")
def left(ctx):
    _handle(ctx, ctx.event["who"], ctx.event["zone"], "leave")


@on_demand
def demo(ctx):
    """'Run now': simulates "The partner arrived at work" (ignoring cooldowns and quiet hours) so you can see the
    notification and hear the announcement right away."""
    zone = next(iter(ZONE_LABELS), f"{PARTNER}'s work")
    name = _canonical(PARTNER) or PEOPLE[-1]
    _handle(ctx, name, zone, "enter", force=True)
    ctx.toast(f"Test: simulated {name} arriving at {_label(zone)}")
