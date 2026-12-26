# Welcome home: when someone ARRIVES (Home Assistant says they came home), the dashboard camera turns on
# and watches for the first motion. As soon as it sees someone, Flick greets the person by name, out loud,
# and the camera goes off again -- the same idea as the morning greeting, but started by a location change
# instead of by the clock.
#
# Limitation: without local face recognition (see automations/README.md, "Faces"), the camera only sees
# "movement", not who it is -- if someone who was already home walks past first, the greeting is still for the
# person who arrived. If face recognition is enabled and enrolled, @on_face below greets the recognized person
# exactly, as soon as the camera is confident, instead of waiting for (or guessing from) plain motion.
# Set REQUIRE_MOTION = False to greet on arrival instead of waiting for the camera at all.
#
# Test without walking anywhere:  cli test welcome_home --simulate-arrive Alex   (arms the camera), then wave at the
# dashboard. Or press "Run now" on the Automations tab (the demo below does the same for the first name in PEOPLE).

from automations import on_presence, on_motion, on_face, on_demand, every, OWNER, PARTNER

META = {
    "id": "welcome_home",
    "name": "Welcome home",
    "enabled": True,
    "description": "When someone arrives home, the dashboard camera watches for the first motion and greets them by name.",
}

PEOPLE = [OWNER, PARTNER]        # Home Assistant names to greet; an arrival from anyone else is ignored

REQUIRE_MOTION = True           # True = wait for movement on the camera; False = greet right on arrival
WATCH_MINUTES = 15              # how long the camera watches after an arrival before giving up
MIN_MOTION_SECONDS = 1.5        # how long the movement must last (the dashboard never reports less than 1.5)

MIN_AWAY_MINUTES = 10           # ignore GPS flapping: only count an arrival if they were away at least this long
COOLDOWN_MINUTES = 30           # don't greet the same person again within this many minutes
GREET_FIRST_ONLY = False        # True = only greet the first person home (skip if someone's already there)

GREETINGS = {
    "00:00": "Oh, hi {name}.",
    "06:00": "Good morning, {name}!",
    "12:00": "Good afternoon, {name}!",
    "18:00": "Good evening, {name}",
}
GREETING_WHEN_OTHERS_HOME = "Welcome home, {name}!"   # used instead when someone else is already home

WAKE_SCREEN = True               # wake the dashboard before speaking
# Music: if a YouTube video/playlist has been set for "welcome_home" from the YouTube tab/panel, that plays;
# otherwise MUSIC_ON_ARRIVAL (a Navidrome song, artist, album, playlist or genre) does. "" = no Navidrome fallback.
MUSIC_ON_ARRIVAL = "Karl Marx in the Bath"
MUSIC_ONLY_IF_NOT_PLAYING = True     # don't interrupt music that's already playing
NOTIFY_OTHERS = False            # text other PEOPLE who aren't home yet: "<name> is home"


def _same(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return bool(a and b) and (a == b or a.split()[0] == b.split()[0])

def _canonical(who):
    return next((p for p in PEOPLE if _same(p, who)), None)

def _key(name):
    return name.strip().lower().split()[0]

def _hhmm(ctx):
    return ctx.now().strftime("%H:%M")

def _until(ctx, minutes):
    t = ctx.now()
    m = min(t.hour * 60 + t.minute + minutes, 23 * 60 + 59)
    return f"{m // 60:02d}:{m % 60:02d}"

def greeting_text(ctx, name, others):
    if others:
        return GREETING_WHEN_OTHERS_HOME.format(name=name)
    hhmm = _hhmm(ctx)
    pick = GREETINGS[sorted(GREETINGS)[0]]
    for at in sorted(GREETINGS):
        if at <= hhmm:
            pick = GREETINGS[at]
    return pick.format(name=name)

def _load(ctx):
    return dict(ctx.state.get("pending") or {})

def _save(ctx, pending):
    ctx.state["pending"] = pending

def _waiting(ctx, pending):
    if pending:
        names = " and ".join(v["name"] for v in pending.values())
        ctx.waiting(f"for the first motion after {names} arrived")
    else:
        ctx.waiting(None)

def _camera_on(ctx, until):
    ok = ctx.dashboard.camera(True, until=until, reason="welcome home")
    ctx.state["camera_on"] = bool(ok)
    return bool(ok)

def _camera_off(ctx, why):
    if ctx.state.get("camera_on"):
        ctx.dashboard.camera(False, reason=why)
    ctx.state["camera_on"] = False

def _arm(ctx, name):
    key = _key(name)
    pending = _load(ctx)
    until = _until(ctx, WATCH_MINUTES)
    pending[key] = {"name": name, "deadline": ctx.now().timestamp() + WATCH_MINUTES * 60, "until": until}
    _save(ctx, pending)
    if _camera_on(ctx, until):
        ctx.log(f"{name} arrived: camera on until {until}, waiting for motion")
    else:
        ctx.log(f"{name} arrived: dashboard not connected; will keep trying until {until}")
    _waiting(ctx, pending)

def _greet(ctx, entries):
    names = [n for n, _ in entries]
    if len(names) > 1:
        text = GREETING_WHEN_OTHERS_HOME.format(name=" and ".join(names))
    else:
        others = [p for p in ctx.people.home() if not _same(p, names[0])]
        if GREET_FIRST_ONLY and others:
            ctx.log(f"{names[0]} arrived: not first home ({', '.join(others)} already here): skipped (GREET_FIRST_ONLY)")
            return True
        text = greeting_text(ctx, names[0], others)
    if WAKE_SCREEN:
        ctx.dashboard.wake()
    if not ctx.say(text):
        return False
    now = ctx.now().timestamp()
    for name, key in entries:
        ctx.state[f"greeted:{key}"] = now
    ctx.log(f"greeted {' and '.join(names)} at {_hhmm(ctx)}: {text}")

    if not MUSIC_ONLY_IF_NOT_PLAYING or not ctx.music.is_playing():
        if not ctx.music.play_choice() and MUSIC_ON_ARRIVAL:
            ctx.music.play(MUSIC_ON_ARRIVAL)
    if NOTIFY_OTHERS:
        for p in PEOPLE:
            if not any(_same(p, n) for n in names) and not ctx.people.is_home(p):
                ctx.notify(p, f"{' and '.join(names)} is home")
    return True


@on_presence("anyone", "leave")
def left(ctx):
    name = _canonical(ctx.event["who"])
    if not name:
        return
    ctx.state[f"away:{_key(name)}"] = ctx.now().timestamp()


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

    last_greeted = ctx.state.get(f"greeted:{key}")
    if last_greeted is not None and now - last_greeted < COOLDOWN_MINUTES * 60:
        ctx.log(f"{name} arrived: greeted {round((now - last_greeted) / 60, 1)} min ago already (cooldown {COOLDOWN_MINUTES}m): skipped")
        return

    others = [p for p in ctx.people.home() if not _same(p, name)]
    if GREET_FIRST_ONLY and others:
        ctx.log(f"{name} arrived: not first home ({', '.join(others)} already here): skipped (GREET_FIRST_ONLY)")
        return

    if ctx.quiet_hours():
        ctx.log(f"{name} arrived: skipped: quiet hours")
        return

    if REQUIRE_MOTION:
        _arm(ctx, name)
    elif not _greet(ctx, [(name, key)]):
        ctx.log(f"{name} arrived: couldn't speak the greeting")


@on_motion
def first_motion(ctx):
    pending = _load(ctx)
    now = ctx.now().timestamp()
    live = {k: v for k, v in pending.items() if v.get("deadline", 0) > now}
    if not live:
        return
    seconds = ctx.event.get("seconds")
    if seconds is not None and seconds < MIN_MOTION_SECONDS:
        return
    if ctx.quiet_hours():
        for v in live.values():
            ctx.log(f"motion at {_hhmm(ctx)} but it is quiet hours: no greeting for {v['name']}")
        pending = {k: v for k, v in pending.items() if k not in live}
        _save(ctx, pending)
        _camera_off(ctx, "welcome home: quiet hours")
        _waiting(ctx, pending)
        return
    if not _greet(ctx, [(v["name"], k) for k, v in live.items()]):
        ctx.log("couldn't speak the greeting; will try again on the next motion")
        return
    pending = {k: v for k, v in pending.items() if k not in live}
    _save(ctx, pending)
    if not pending:
        _camera_off(ctx, "welcome home: greeted")
    _waiting(ctx, pending)


@on_face("anyone")
def face_seen(ctx):
    """Local face recognition (if enabled) confirmed exactly who it is: greet that person by name right away,
    instead of waiting for (or guessing from) plain motion. Never fires for an unrecognized face. If the
    recognized person isn't one we're waiting on (not arrived, already greeted, or not in PEOPLE), this does
    nothing and the plain @on_motion flow below is unaffected -- same pending dict, so whichever of the two
    greets first "uses up" the arrival and the other sees nothing left to do (no double greeting)."""
    name = _canonical(ctx.event["who"])
    if not name:
        return
    key = _key(name)
    pending = _load(ctx)
    if key not in pending:
        return
    if ctx.quiet_hours():
        return   # @every(30) below already logs/cleans up the quiet-hours case for every pending arrival
    if not _greet(ctx, [(name, key)]):
        ctx.log(f"{name} recognized by face but couldn't speak the greeting; will try again on the next motion")
        return
    pending = {k: v for k, v in pending.items() if k != key}
    _save(ctx, pending)
    if not pending:
        _camera_off(ctx, "welcome home: greeted")
    _waiting(ctx, pending)


@every(30)
def keep_watching(ctx):
    pending = _load(ctx)
    now = ctx.now().timestamp()

    expired = [k for k, v in pending.items() if v.get("deadline", 0) <= now]
    for k in expired:
        ctx.log(f"no motion within {WATCH_MINUTES} min of {pending[k]['name']} arriving: nobody greeted")
        del pending[k]
    if expired:
        _save(ctx, pending)
        _waiting(ctx, pending)

    if not pending:
        if ctx.state.get("camera_on"):
            _camera_off(ctx, "welcome home over")
        return

    until = max(v["until"] for v in pending.values())
    if not ctx.state.get("camera_on"):
        if ctx.dashboard.connected() and _camera_on(ctx, until):
            ctx.log(f"dashboard connected at {_hhmm(ctx)}: camera on until {until}")
    elif not ctx.dashboard.camera_wanted().get("on"):
        ctx.dashboard.camera(True, until=until, reason="welcome home")
        ctx.log("the camera request was lost (taskd-api restarted?): sent it again")


@on_demand
def demo(ctx):
    """'Run now': pretend the first person in PEOPLE just arrived. Wave at the dashboard to hear the greeting."""
    name = PEOPLE[0]
    _arm(ctx, name)
    ctx.toast(f"Armed for {name}: move in front of the dashboard within {WATCH_MINUTES} min to hear the greeting")
