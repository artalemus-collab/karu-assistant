# Funny greeting: when the local face recognition (see automations/README.md, "Faces") recognizes someone,
# Flick says one funny, personal line out loud -- rotating through each person's list without repeating until
# all of them have been used, with a cooldown so it doesn't say something every single time you walk past.
#
# This only ever fires for a face the camera is actually confident about (see faces.py): an unrecognized face
# never reaches here. Off by default -- turn it on once your own lines (below) replace the placeholders.
#
# Test without walking anywhere: cli test funny_greeting --simulate-face Alex

import random
from automations import on_face, on_demand, OWNER, PARTNER

META = {
    "id": "funny_greeting",
    "name": "Funny greeting",
    "enabled": True,
    "description": "When the camera recognizes someone, says a rotating, personal, funny line out loud.",
}

COOLDOWN_MINUTES = 180   # don't say another line to the same person within this many minutes

# One list per person (edit these -- what's here is a placeholder). Keep every line friendly: never mean,
# never about anyone's appearance, weight or anything they'd be sensitive about -- just affectionate silliness.
LINES = {
    OWNER: [
        "Look who is here. The person who says one more tweak and means it.",
        f"Welcome back, {OWNER}. The code is still exactly as broken as you left it. I checked.",
        f"Oh, it is {OWNER}. Right on time for absolutely nothing in particular.",
        f"{OWNER} has entered the room. Rendering time, four seconds. Charm, still loading.",
        f"Good to see you, {OWNER}. I hope you brought snacks. The fridge and I have a serious trust issue.",
        f"Careful, {OWNER}. If you stand still, I might start calling you a prop in a Blender scene.",
        f"Hello {OWNER}. Fun fact: the bear is also pretending to work. We are all just doing our best.",
        f"Welcome, {OWNER}. Please leave your semicolons at the door.",
        f"Ah, {OWNER}. Still using more tabs than a restaurant on a Saturday night.",
        f"{OWNER} detected. Switching to my best behaviour. It will last about ten seconds.",
    ],
    PARTNER: [
        f"Welcome home, {PARTNER}. The house was getting boring without you.",
        f"{PARTNER} is here. Everyone act natural. Especially the bear.",
        f"Good to see you, {PARTNER}. I kept the screen warm for you. It was a lot of work.",
        f"Hello {PARTNER}. I have prepared absolutely nothing, but I am very happy you are here.",
        "Look who is back. I would fix my hair, but I do not have any.",
        f"{PARTNER}, you made it. The snacks have been very nervous.",
        f"Welcome, {PARTNER}. I counted the minutes. It was seven hundred, give or take.",
        f"Hi {PARTNER}. I never forget a face. Unlike some people with keys.",
        f"{PARTNER} has arrived. Please keep your arms and legs inside the house at all times.",
        f"Good to see you, {PARTNER}. Tea, coffee, or a motivational speech from a bear?",
    ],
}
GENERIC = [     # used for anyone enrolled who has no list of their own above
    "Oh, hello there! I recognize that face.",
    "Well hello! Good to see a familiar one.",
    "Hey, there you are.",
]
# Optional bonus: extra lines only used before 12:00 / from 18:00 (added to the person's own list, not instead of it).
MORNING_EXTRA = []
EVENING_EXTRA = []


def _key(name):
    return name.strip().lower().split()[0]

def _pool(ctx, name):
    base = LINES.get(name) or next((v for k, v in LINES.items() if _key(k) == _key(name)), None) or GENERIC
    extra = MORNING_EXTRA if ctx.now().hour < 12 else (EVENING_EXTRA if ctx.now().hour >= 18 else [])
    return base + extra


@on_face("anyone")
def greet(ctx):
    name = ctx.event["who"]
    said_key, used_key = "said:" + _key(name), "used:" + _key(name)
    now = ctx.now().timestamp()
    last = ctx.state.get(said_key)
    if last is not None and now - last < COOLDOWN_MINUTES * 60:
        ctx.log(f"face: {name}, said something {round((now - last) / 60, 1)} min ago already (cooldown {COOLDOWN_MINUTES}m): skipped")
        return
    pool = _pool(ctx, name)
    if not pool:
        ctx.log(f"face: {name}, but no lines configured: skipped")
        return
    used = set(ctx.state.get(used_key) or [])
    left = [l for l in pool if l not in used] or pool
    line = random.choice(left)
    if not ctx.say(line):
        ctx.log(f"face: {name}: couldn't speak the line (quiet hours, or no dashboard connected)")
        return
    used.add(line)
    ctx.state[used_key] = sorted(used) if used < set(pool) else []
    ctx.state[said_key] = now
    ctx.log(f"face: {name}: {line}")


# (voice-only test disabled; see patrol_now at the end of the file)
def demo(ctx):
    """'Run now': say a line for the first name in LINES, ignoring the cooldown."""
    name = next(iter(LINES), None)
    if not name:
        ctx.toast("Add at least one person to LINES first")
        return
    line = random.choice(_pool(ctx, name))
    if ctx.say(line):
        ctx.log(f"demo: {name}: {line}")
    else:
        ctx.toast(f"Couldn't speak: is the dashboard open, started and unmuted? ({ctx.assistant_name} stays silent 22:00-07:00.)")


# ---------------------------------------------------------------------------
# Patrol: every hour the camera goes on for a few minutes to look for a recognized face.
# ---------------------------------------------------------------------------
from automations import every

PATROL = True            # False = only react when another automation already has the camera on
PATROL_FROM = "08:00"    # first patrol of the day
PATROL_TO = "21:00"      # no patrol starts at or after this time
PATROL_MINUTES = 5       # how long the camera watches each hour
PATROL_ONLY_IF_HOME = True   # skip the patrol when Home Assistant says nobody is home

def _hhmm(ctx):
    return ctx.now().strftime("%H:%M")

def _until(ctx, minutes):
    t = ctx.now()
    m = min(t.hour * 60 + t.minute + minutes, 23 * 60 + 59)
    return f"{m // 60:02d}:{m % 60:02d}"

def _end_patrol(ctx, why):
    if ctx.state.get("patrol_on"):
        ctx.dashboard.camera(False, reason="face patrol over")
        ctx.state["patrol_on"] = False
        ctx.waiting(None)
        ctx.log(f"patrol over at {_hhmm(ctx)}: {why}")

def _greeted_since(ctx, since):
    for n in LINES:
        t = ctx.state.get("said:" + _key(n))
        if t and t >= since:
            return True
    return False

def _begin_patrol(ctx):
    until = _until(ctx, PATROL_MINUTES)
    if not ctx.dashboard.camera(True, until=until, reason="face patrol"):
        return False
    now = ctx.now().timestamp()
    ctx.state["patrol_on"] = True
    ctx.state["patrol_started"] = now
    ctx.state["patrol_deadline"] = now + PATROL_MINUTES * 60
    ctx.waiting(f"for a face until {until}")
    ctx.log(f"patrol started at {_hhmm(ctx)}: camera on for {PATROL_MINUTES} min")
    return True

def _skip_once(ctx, slot, why):
    if ctx.state.get("patrol_slot") != slot:
        ctx.state["patrol_slot"] = slot
        ctx.log(f"patrol skipped at {_hhmm(ctx)}: {why}")


@every(30)
def patrol(ctx):
    now = ctx.now().timestamp()
    if ctx.state.get("patrol_on"):
        if _greeted_since(ctx, ctx.state.get("patrol_started") or 0):
            return _end_patrol(ctx, "someone was greeted")
        if now >= (ctx.state.get("patrol_deadline") or 0):
            return _end_patrol(ctx, f"{PATROL_MINUTES} min passed, nobody recognized")
        return
    if not PATROL:
        return
    if not (PATROL_FROM <= _hhmm(ctx) < PATROL_TO) or ctx.now().minute >= PATROL_MINUTES:
        return
    slot = ctx.now().strftime("%Y-%m-%d %H")
    if ctx.state.get("patrol_slot") == slot:
        return
    if ctx.quiet_hours():
        return _skip_once(ctx, slot, "quiet hours")
    if PATROL_ONLY_IF_HOME and not ctx.people.home():
        return _skip_once(ctx, slot, "nobody is home")
    if not ctx.dashboard.connected():
        return
    cam = ctx.dashboard.camera_state()
    if cam.get("mode") == "off":
        return _skip_once(ctx, slot, "the dashboard camera mode is Off")
    if cam.get("on"):
        return _skip_once(ctx, slot, "the camera is already on (another automation is using it)")
    if _begin_patrol(ctx):
        ctx.state["patrol_slot"] = slot


@on_demand
def patrol_now(ctx):
    """'Run now': a real test. Camera on for PATROL_MINUTES; the first recognized face gets a line."""
    if ctx.state.get("patrol_on"):
        ctx.toast("A patrol is already running")
        return
    if _begin_patrol(ctx):
        ctx.toast(f"Patrol started: look at the dashboard for up to {PATROL_MINUTES} min")
    else:
        ctx.toast("Couldn't start: is the dashboard open and connected?")
