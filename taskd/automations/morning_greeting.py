# Morning greeting: in the morning window, the dashboard camera watches for the first person walking past,
# and Flick greets them out loud once. Settings are below; the README explains every ctx call used here.
#
# The flow on a normal morning:
#   07:30  camera on (dashboards in camera mode "Auto"), status: "Waiting for the first motion until 11:00"
#   08:12  someone walks past -> wake the screen, say "Good morning, the owner!", camera off, logged
#   11:00  window over: camera off if still on, everything reset for tomorrow
# Once you have been greeted, the camera stays off for the rest of the day.
# While watching, the camera must stay on: every 30 s, and whenever the dashboard reconnects or reports a camera
# change, what the dashboard says about its camera is compared with what we want, and the request is sent again
# if needed (not when you switched it off by hand, see RESPECT_MANUAL_OFF). If the browser blocks the camera or
# the dashboard's camera mode is Off, that is logged once and shown once as a toast instead of retrying silently.
# Every motion that reaches this automation is logged with what happened ("cli logs morning_greeting").
# Optionally starts music right after the greeting (MUSIC_AFTER_GREETING below; off by default).
# Restarts are safe: what has happened today is kept in ctx.state.
# "Run now" in the Automations panel is a quick voice test: it wakes the screen and says the greeting.

from datetime import timedelta
from automations import on_time, on_motion, on_dashboard, on_demand, every, parse_days

META = {
    "id": "morning_greeting",
    "name": "Morning greeting",
    "enabled": True,
    "description": "Turns the dashboard camera on in the morning and greets the first person it sees, out loud, once a day.",
}

# ------------------------------------------------------------------------------------------
# Settings (all times the home time zone, 24-hour clock)
# ------------------------------------------------------------------------------------------
WATCH_START = "07:30"          # camera on, start watching
WATCH_END = "11:00"            # stop watching (camera off) if nobody was greeted by then
DAYS = "daily"                 # "daily", "weekdays", "weekends" or e.g. "mon,tue,wed"
REQUIRE_SOMEONE_HOME = True    # only greet when Home Assistant says someone is home
MIN_MOTION_SECONDS = 1.5       # how long the motion must last (the dashboard never reports less than 1.5)
WARMUP_SECONDS = 30            # ignore motion this long after the camera starts (start-up flicker, auto-exposure)
MIN_MOTION_LEVEL = 0           # ignore weaker motion than this (0 = off; check the "level" in the log, then raise it)
CAMERA_REFRESH_SECONDS = 300   # while watching, send the "camera on" request again this often as a safety net

# Greeting by time of day: the last entry whose time has passed is used.
# {name} becomes ", the owner" when exactly one person is home, and nothing otherwise.
GREETING = {
    "05:00": "Good morning{name}!",
    "10:00": "Good morning{name}! Slow start today?",
    "12:00": "Good afternoon{name}!",
    "18:00": "Good evening{name}!",
}

CAMERA_OFF_AFTER = True        # turn the camera off right after greeting (otherwise at WATCH_END)
OPTIONAL_WEATHER = False       # add today's weather to the greeting
FORCE_CAMERA = True            # the 07:30 start (and re-requests) beat a manual 🎥 hold; nothing beats camera mode Off
RESPECT_MANUAL_OFF = True      # you tapped 🎥 off during the window: leave it off until WATCH_END (False = turn it back on)
CAMERA_RETRY_SECONDS = 20      # ask for the camera again at most this often when it is off
MOTION_LOG_EVERY = 60          # the same "motion, but no greeting because ..." line at most once a minute

# If a YouTube video/playlist has been set for "morning_greeting" from the YouTube tab/panel, that plays once
# greeted; otherwise MUSIC_AFTER_GREETING (a Navidrome song, artist, album, playlist or genre) does.
MUSIC_AFTER_GREETING = ""      # "" = no Navidrome fallback
MUSIC_VOLUME = None            # 0-100 to set when starting MUSIC_AFTER_GREETING; None = leave the volume as it is
MUSIC_ONLY_IF_NOT_PLAYING = True    # don't touch music that's already playing
MUSIC_IGNORE_QUIET_HOURS = False    # quiet hours (22:00-07:00) silence this music too, unless True


# ------------------------------------------------------------------------------------------
# helpers (plain functions: no trigger line, so the engine never calls them by itself)
# ------------------------------------------------------------------------------------------
def today(ctx):
    return ctx.now().date().isoformat()

def hhmm(ctx):
    return ctx.now().strftime("%H:%M")

def watch_day(ctx):
    return ctx.now().weekday() in parse_days(DAYS)

def in_window(ctx):
    return watch_day(ctx) and WATCH_START <= hhmm(ctx) < WATCH_END

def watching(ctx):
    return ctx.state.get("phase") == "watching" and ctx.state.get("day") == today(ctx) and hhmm(ctx) < WATCH_END

def next_start(ctx):
    """The next WATCH_START on a watch day, after now (for the dashboard chip: "auto: idle, next 07:30")."""
    hh, mm = map(int, WATCH_START.split(":"))
    for i in range(8):
        d = (ctx.now() + timedelta(days=i)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if d > ctx.now() and d.weekday() in parse_days(DAYS):
            return d
    return None

def greeting_text(ctx):
    pick = GREETING[sorted(GREETING)[0]]
    for at in sorted(GREETING):
        if at <= hhmm(ctx):
            pick = GREETING[at]
    home = ctx.people.home()
    name = f", {home[0]}" if len(home) == 1 else ""
    text = pick.format(name=name)
    if OPTIONAL_WEATHER:
        text += " " + ctx.weather_summary()
    return text

def note_once(ctx, key, message):
    """Log a camera situation once (not on every 30 s check)."""
    if ctx.state.get("camera_note") != key:
        ctx.state["camera_note"] = key
        ctx.log(message)

def problem_once(ctx, key, toast, line):
    """A camera problem we can't fix ourselves: one clear log line and one toast, no silent retries."""
    if ctx.state.get("camera_note") != key:
        ctx.state["camera_note"] = key
        ctx.log(line)
        ctx.toast(toast)

def request_camera(ctx, min_gap, force=FORCE_CAMERA):
    """Ask the dashboard for the camera until WATCH_END, at most once per min_gap seconds."""
    t = ctx.now().timestamp()
    if t - (ctx.state.get("camera_asked") or 0) < min_gap:
        return False
    ctx.state["camera_asked"] = t
    was_on = ctx.state.get("camera_on")
    ok = ctx.dashboard.camera(True, until=WATCH_END, reason="morning greeting", force=force)
    ctx.state["camera_on"] = bool(ok)
    if ok and not was_on:
        ctx.state["warmup_until"] = t + WARMUP_SECONDS
    return ok

def camera_off(ctx, reason):
    ctx.dashboard.camera(False, reason=reason, next=next_start(ctx))
    ctx.state["camera_on"] = False

def ensure_camera(ctx, note=""):
    """While watching: compare what the dashboard reports with what we want, and fix what we can.
    Safe to call again and again; does nothing once today's greeting is done."""
    if not watching(ctx):
        return
    if not ctx.dashboard.connected():
        if not ctx.state.get("offline_logged"):
            ctx.log(f"dashboard not connected at {hhmm(ctx)}: the camera goes on as soon as it connects{note}")
            ctx.state["offline_logged"] = True
        ctx.state["camera_on"] = False
        return
    if ctx.state.get("offline_logged"):                          # it just connected
        ctx.state["offline_logged"] = False
        if request_camera(ctx, 0):
            ctx.log(f"dashboard connected at {hhmm(ctx)}: camera on until {WATCH_END}")
        return
    if not ctx.state.get("camera_on") and not ctx.state.get("manual_off"):
        if request_camera(ctx, 0 if not ctx.state.get("camera_asked") else CAMERA_RETRY_SECONDS) and not ctx.state.get("camera_note"):
            ctx.log(f"camera on until {WATCH_END}{note}")
            ctx.state["camera_note"] = "on"
        return
    cam, wanted = ctx.dashboard.camera_state(), ctx.dashboard.camera_wanted()
    reason, mode, hold = cam.get("reason"), cam.get("mode"), cam.get("hold") or {}
    if mode == "off" or reason == "mode off":
        return problem_once(ctx, "mode off", "camera mode is off",
                            "the dashboard camera mode is Off (⚙︎ on the dashboard), so it can't watch; no greeting until it is Auto or On")
    if reason == "blocked":
        return problem_once(ctx, "blocked", "camera blocked: allow it in the browser",
                            f"the browser blocks the camera (at {hhmm(ctx)}): allow it for this site; it starts by itself once allowed")
    if cam.get("on"):
        if ctx.state.get("manual_off") and hold.get("on"):      # you switched it back on by hand: watch again
            ctx.state["manual_off"] = False
            request_camera(ctx, 0, force=True)
            note_once(ctx, "on", f"camera switched back on by hand at {hhmm(ctx)}: watching again")
            ctx.waiting(f"for the first motion until {WATCH_END}")
        elif mode != "on" and not wanted.get("on"):             # on, but taskd-api forgot the request: it would switch off
            if request_camera(ctx, CAMERA_RETRY_SECONDS):
                ctx.log("the camera request had been lost (taskd-api restarted?): sent it again")
        elif ctx.state.get("camera_note") not in (None, "on"):
            note_once(ctx, "on", f"camera is on again at {hhmm(ctx)}")
            ctx.waiting(f"for the first motion until {WATCH_END}")
        elif mode == "auto" and not hold:
            request_camera(ctx, CAMERA_REFRESH_SECONDS)          # quiet safety net
        return
    if reason == "manual":                                       # a 🎥 tap in auto mode (a 15-minute hold)
        if RESPECT_MANUAL_OFF:
            if not ctx.state.get("manual_off"):
                ctx.state["manual_off"] = True
                camera_off(ctx, "you switched it off")           # keeps it off after the hold ends
                note_once(ctx, "manual", f"camera switched off by hand at {hhmm(ctx)}: leaving it off until {WATCH_END}")
                ctx.waiting(f"camera switched off by hand; no greeting until {WATCH_END} unless you turn it back on")
            return
        if request_camera(ctx, CAMERA_RETRY_SECONDS, force=True):
            note_once(ctx, "manual", f"camera switched off by hand at {hhmm(ctx)}: turning it back on (RESPECT_MANUAL_OFF = False)")
        return
    if ctx.state.get("manual_off"):
        return                                    # we turned it off for you (RESPECT_MANUAL_OFF)
    if request_camera(ctx, CAMERA_RETRY_SECONDS):
        note_once(ctx, f"off:{reason}", f"camera was off at {hhmm(ctx)} (reason: {reason or 'not reported yet'}): asked for it again")

def motion_note(ctx, outcome):
    """Log every accepted motion with what happened; the same non-greeting outcome at most once a minute."""
    e = ctx.event
    t = ctx.now().timestamp()
    seen = ctx.state.get("motion_log") or {}
    last, skipped = seen.get(outcome, [0, 0])
    if outcome != "greeted" and t - last < MOTION_LOG_EVERY:
        seen[outcome] = [last, skipped + 1]
        ctx.state["motion_log"] = seen
        return
    seen[outcome] = [t, 0]
    ctx.state["motion_log"] = seen
    detail = ", ".join(x for x in (f"level {e['level']:g}" if e.get("level") is not None else "",
                                   f"{e['seconds']:g} s" if e.get("seconds") is not None else "") if x)
    more = f" (+{skipped} more like it in the last minute)" if skipped else ""
    ctx.log(f"motion received at {ctx.now().strftime('%H:%M:%S')}" + (f" ({detail})" if detail else "") + f": {outcome}{more}")

def maybe_play_music(ctx):
    """After a successful greeting: play the saved YouTube/Navidrome choice (set for "morning_greeting" from the
    YouTube tab/panel) if there is one, else MUSIC_AFTER_GREETING (Navidrome) -- unless it's already playing
    (MUSIC_ONLY_IF_NOT_PLAYING), or there's no dashboard connected to actually play it."""
    if not ctx.dashboard.connected():
        ctx.log("music after greeting skipped: dashboard not connected")
        return
    if MUSIC_ONLY_IF_NOT_PLAYING and ctx.music.is_playing():
        return
    if ctx.music.play_choice():
        return
    if MUSIC_AFTER_GREETING and ctx.music.play(MUSIC_AFTER_GREETING, ignore_quiet_hours=MUSIC_IGNORE_QUIET_HOURS) and MUSIC_VOLUME is not None:
        ctx.music.volume(MUSIC_VOLUME)

def start_window(ctx, note=""):
    for k in ("greeted_at", "camera_note", "camera_asked", "manual_off", "motion_log", "offline_logged"):
        ctx.state.delete(k)
    ctx.state["day"] = today(ctx)
    ctx.state["phase"] = "watching"
    ctx.state["nobody_logged"] = False
    ctx.state["speak_failed"] = 0
    ctx.state["camera_on"] = False
    ctx.waiting(f"for the first motion until {WATCH_END}")
    ensure_camera(ctx, note)

def end_window(ctx, note=""):
    phase = ctx.state.get("phase")
    if phase not in ("watching", "done"):
        return                                    # nothing to clean up (not logged)
    if ctx.state.get("camera_on") or ctx.state.get("manual_off"):
        camera_off(ctx, "morning greeting over")
    if phase == "watching":
        ctx.log(f"window over{note}: nobody was greeted today")
    ctx.state["phase"] = "idle"
    ctx.state["camera_on"] = False
    ctx.waiting(None)


# ------------------------------------------------------------------------------------------
# handlers
# ------------------------------------------------------------------------------------------
@on_time(WATCH_START, days=DAYS)
def start_watching(ctx):
    if ctx.state.get("day") == today(ctx) and ctx.state.get("phase") in ("watching", "done"):
        if ctx.state.get("phase") == "watching":
            ensure_camera(ctx)                    # still watching today: just make sure the camera is on
        return                                    # already greeted today: leave the camera off
    start_window(ctx)


@every(30)
def keep_watching(ctx):
    phase, day = ctx.state.get("phase"), ctx.state.get("day")
    if phase in ("watching", "done") and day != today(ctx):
        end_window(ctx, f" (left over from {day})")          # e.g. the engine was off over WATCH_END
        phase = "idle"
    if in_window(ctx) and day != today(ctx):
        start_window(ctx, f" (started late at {hhmm(ctx)}: the engine wasn't running at {WATCH_START})")
        return
    if phase != "watching" or day != today(ctx):
        return
    if hhmm(ctx) >= WATCH_END:
        end_window(ctx, " (the end of the window was missed, cleaned up now)")
        return
    ensure_camera(ctx)


@on_dashboard
def dashboard_changed(ctx):
    ensure_camera(ctx)                            # reconnect, page reload, camera switched off / blocked / mode changed


@on_motion
def first_motion(ctx):
    if not watch_day(ctx):
        return motion_note(ctx, f"not a watch day (DAYS = {DAYS})")
    if not in_window(ctx):
        return motion_note(ctx, f"outside the window ({WATCH_START}-{WATCH_END})")
    if ctx.state.get("day") != today(ctx):
        start_window(ctx, " (started by motion)")
    if ctx.state.get("phase") != "watching":
        return motion_note(ctx, f"already greeted today at {ctx.state.get('greeted_at')}")
    seconds = ctx.event.get("seconds")
    if seconds is not None and seconds < MIN_MOTION_SECONDS:
        return motion_note(ctx, f"too short ({seconds:g} s < {MIN_MOTION_SECONDS:g} s)")
    if ctx.now().timestamp() < (ctx.state.get("warmup_until") or 0):
        return motion_note(ctx, f"camera just started: ignored for {WARMUP_SECONDS} s while it settles")
    level = ctx.event.get("level")
    if level is not None and level < MIN_MOTION_LEVEL:
        return motion_note(ctx, f"too weak (level {level:g} < {MIN_MOTION_LEVEL:g})")
    if REQUIRE_SOMEONE_HOME and not ctx.people.home():
        return motion_note(ctx, "nobody is home: no greeting")
    text = greeting_text(ctx)
    ctx.dashboard.wake()
    if not ctx.say(text):
        ctx.state["speak_failed"] = ctx.state.get("speak_failed", 0) + 1
        if ctx.state["speak_failed"] == 1:
            ctx.toast(text)                       # show it on screen at least once
            ctx.log("couldn't speak the greeting (dashboard not started, muted, or quiet hours?): showed it on screen, will try to speak again on the next motion")
        return motion_note(ctx, "couldn't speak the greeting")
    ctx.state["phase"] = "done"
    ctx.state["greeted_at"] = hhmm(ctx)
    if CAMERA_OFF_AFTER and ctx.state.get("camera_on"):
        camera_off(ctx, "greeted")
    ctx.waiting(None)
    motion_note(ctx, "greeted")
    ctx.log(f"greeted at {hhmm(ctx)}: {text}")
    maybe_play_music(ctx)


@on_time(WATCH_END, days=DAYS)
def stop_watching(ctx):
    end_window(ctx)


@on_demand
def demo(ctx):
    """'Run now': a real test. Turns the camera on and waits for movement; the greeting plays on the first motion."""
    if not in_window(ctx):
        ctx.toast(f"The test only works between {WATCH_START} and {WATCH_END} (motion outside the window is ignored)")
        return
    start_window(ctx, " (test from Run now)")
    ctx.toast(f"Armed: wait {WARMUP_SECONDS} s, then move in front of the dashboard to hear the greeting")
    ctx.log(f"test armed at {hhmm(ctx)}: waiting for real motion")

