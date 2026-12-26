# Automations

Small Python files that make the home assistant do things on its own: greet you in the morning, play music
when you come home, send a phone notification. **One file in this folder = one automation.**

You don't need to know much Python. If you can write a JavaScript event handler, you can write one of these:
a decorator line says *when* (`@on_time("08:00")`), and the function below it says *what* (`ctx.say("Hi")`).

```python
from automations import on_time

META = {"id": "coffee", "name": "Coffee reminder", "enabled": True, "description": "Reminds me about coffee at 08:00."}

@on_time("08:00", days="weekdays")
def remind(ctx):
    ctx.say("Coffee time!")
```

Save that as `automations/coffee.py` and it is live within 2 seconds. No restart.

---

## Contents
1. [How it works](#1-how-it-works)
2. [Quick start](#2-quick-start)
3. [Anatomy of an automation file](#3-anatomy-of-an-automation-file)
4. [API reference: triggers](#4-api-reference-triggers)
5. [API reference: ctx](#5-api-reference-ctx)
6. [Rules the engine always applies](#6-rules-the-engine-always-applies)
7. [Add, change, disable, test, remove](#7-add-change-disable-test-remove)
8. [Command line](#8-command-line)
9. [Safety rules](#9-safety-rules)
10. [Troubleshooting](#10-troubleshooting)
11. [Worked examples](#11-worked-examples)
12. [YouTube: videos and playlists as the welcome-home/morning song](#12-youtube-videos-and-playlists-as-the-welcome-homemorning-song)
13. [Faces: local face recognition](#13-faces-local-face-recognition)
14. [Where things live](#14-where-things-live)

---

## 1. How it works

Three programs work together:

```
 ┌──────────────────────┐   HTTP + token    ┌──────────────────────┐   polls every 1 s   ┌──────────────────────┐
 │ automations engine   │ ────────────────▶ │ taskd-api            │ ◀────────────────── │ dashboard (/dash)    │
 │ (taskd-automations)  │                   │ (port 8700)          │                     │ browser on the big   │
 │ runs automations/*.py│ ◀──────────────── │                      │ ──────────────────▶ │ screen               │
 └──────────────────────┘  motion, people,  └──────────────────────┘  say / wake / toast  └──────────────────────┘
                           commands          ▲   │  Home Assistant       / camera events   │ motion events
                                             │   ▼  (people, phones)                       ▼ (POST /dash/event)
```

- **The engine** (`automations/engine.py`, systemd service `taskd-automations`) loads every file here and
  decides when to run each handler. It has no network port of its own; it only talks to taskd-api.
- **taskd-api** is the middleman. It holds a short queue of events for the dashboard (`/dash/inbox`),
  reads people and sends phone notifications through Home Assistant, and passes on what the engine reports.
- **The dashboard** polls taskd-api every second. It speaks `say` events with the Piper voice (the music ducks,
  Karu gets excited), shows `toast` events, wakes up on `wake`, and switches its camera on `camera`
  events. It also sends events back: `motion` (only after 1.5 s of sustained motion, at most one per 10 s),
  `camera_state` and `connected`.

The path of one morning greeting, step by step:

1. 07:30 the home time zone: the engine runs your `@on_time("07:30")` handler, which calls `ctx.dashboard.camera(True, until="11:00")`.
2. The engine sends `POST /dash/push {type: "camera", payload: {on: true, until: "…T11:00:00+04:00"}}` to taskd-api.
3. The dashboard picks it up within a second and turns its camera on (in camera mode **Auto**, the default; see [The dashboard camera](#the-dashboard-camera)).
4. You walk past. The dashboard sends `POST /dash/event {type: "motion", level: 9.1}`.
5. The engine reads it from `GET /dash/events` and runs your `@on_motion` handler, which calls `ctx.say("Good morning, Alex!")`.
6. The engine sends `POST /dash/push {type: "say", …}`, and the dashboard speaks it.

Every 2 seconds the engine also reports its status and run log to taskd-api. That is what the **Automations**
panel on the dashboard and the **Automations** tab in the app show, and where **Pause**, **Pause all** and **Run now** come from.

---

## 2. Quick start

```bash
cd ~/karu/taskd
cp automations/_template.py automations/hello.py
# edit hello.py: set META "id" to "hello" and change what it does
~/karu/venv/bin/python -m automations.cli test hello          # dry run: prints what WOULD happen
~/karu/venv/bin/python -m automations.cli list                # is it loaded? any errors?
journalctl -u taskd-automations -f                                 # watch the engine live
```

In this README, `cli` means `~/karu/venv/bin/python -m automations.cli`, run from `~/karu/taskd`.

---

## 3. Anatomy of an automation file

```python
from automations import on_time, on_motion          # 1. import the triggers you use

META = {                                             # 2. who this automation is
    "id": "morning_hello",                           #    lowercase, digits, _ ; same as the file name
    "name": "Morning hello",                         #    shown in the dashboard and the app
    "enabled": True,                                 #    False = never runs on its own
    "description": "Says hello on the first motion after 07:00.",
}

START = "07:00"                                      # 3. settings in CAPITALS at the top

@on_motion                                           # 4. handlers: a trigger line + a function(ctx)
def hello(ctx):
    if ctx.now().strftime("%H:%M") < START:
        return
    if ctx.once_per_day("hello"):
        ctx.say("Hello!")
```

- **File name**: lowercase with `_`, ending in `.py`. Files starting with `_` are ignored (use that for drafts).
  The framework files `engine.py`, `ctx.py`, `cli.py` and `__init__.py` are not automations.
- **META** is required. `id` defaults to the file name; keep them the same. Two files with the same id: the one
  named after the id wins, the other shows an error.
- **Handlers** are functions with exactly one argument, `ctx`. One function can have several trigger lines;
  one file can have many handlers.
- Python basics you'll need: indentation instead of `{}`, `if x:` / `elif` / `else:`, `and` / `or` / `not`,
  `f"Hello {name}"` is a template string, lists are `["a", "b"]`, `len(list)`, `return` ends the function early.

---

## 4. API reference: triggers

All times are **the home time zone** (24-hour clock), never the server's own clock.

### `@on_time(at, days="daily")`
Runs at a clock time on the given days. Once per day per trigger, even across restarts.
`days` can be `"daily"`, `"weekdays"` (Mon-Fri), `"weekends"`, `"mon,wed,fri"` or a list `["sat", "sun"]`.
```python
@on_time("07:30", days="weekdays")
def wake_up(ctx): ctx.say("Time to get up.")
```
If the engine was down at that moment, it still runs once if it comes back **within 5 minutes**; later than that, it skips that day.

### `@on_motion`
Runs when the dashboard camera sees sustained motion (1.5 s), at most once every 10 s.
The camera must be on: the dashboard is in camera mode "On", or in "Auto" (the default) and an automation turned it on.
```python
@on_motion
def moved(ctx): ctx.log(f"motion level {ctx.event['level']}")
```
A motion handler that returns without doing anything is not logged and doesn't count toward the hourly limit, so it's fine for it to be called often.

### `@on_presence(who, change)`
Runs when a person arrives home (`"arrive"`) or leaves (`"leave"`), from Home Assistant (checked every 15 s).
`who` is a Home Assistant name, first name or full, any case (`"Alex"`), or `"anyone"`.
```python
@on_presence("anyone", "arrive")
def welcome(ctx): ctx.toast(f"Welcome home, {ctx.event['who']}")
```

### `@on_near_home(who, km)`
Runs once when a person comes within `km` of home while not home yet. It re-arms after they go
further than 1.2 × `km` away. If they are already inside the circle when the engine first sees them, it waits for the next approach.
```python
@on_near_home("Alex", 2)
def almost_home(ctx): ctx.say("Alex is almost home.")
```

### `@on_zone(who="anyone", zone="any", change="enter")`
More general than `@on_presence`, which only ever looks at home/not-home: runs on **any** Home Assistant zone
change (checked the same way, every 15 s) -- a custom zone's own friendly name (e.g. `"Robin's work"`), not just
home. `change` is `"enter"` or `"leave"`; `zone` is a zone's name as Home Assistant reports it, `"not_home"`
(no recognized zone), or `"any"` (every change, to any zone). A single Home Assistant state change (e.g. home →
"Robin's work") fires **both**: `"leave"` for the zone just left, then `"enter"` for the new one -- so
`@on_zone(zone="home", change="leave")` is how to react to someone leaving home, and plain `@on_presence` stays
the simplest choice when only home/not-home matters.
```python
@on_zone("anyone", "any", "enter")
def arrived_somewhere(ctx): ctx.log(f"{ctx.event['who']} arrived at {ctx.event['zone']}")

@on_zone("Robin", "Robin's work", "enter")
def robin_at_work(ctx): ctx.notify("Alex", "Robin is at work")
```

### `@on_face(who="anyone")`
Runs when local face recognition (see [section 13](#13-faces-local-face-recognition)) recognizes an enrolled
person -- never for an unrecognized face. `who` is an enrolled name, first or full, any case, or `"anyone"`.
```python
@on_face("anyone")
def seen(ctx): ctx.say(f"Hi {ctx.event['who']}!")
```

### `@on_dashboard`
Runs when the dashboard reconnects (a page load, or the first sign of life after a minute of silence) or reports a
camera change (on/off, or a new reason). Use it to fix things right away instead of waiting for an `@every` check.
```python
@on_dashboard
def dash(ctx):
    if ctx.event["change"] == "camera" and ctx.event["camera"].get("reason") == "blocked":
        ctx.toast("camera blocked: allow it in the browser")
```

### `@every(seconds)`
Runs repeatedly, every `seconds` (minimum 10). The first run is one interval after the file loads.
Runs that do nothing are not logged and don't count, so use it for checks like "retry until …".
```python
@every(60)
def check(ctx):
    if ctx.state.get("pending") and ctx.dashboard.connected():
        ctx.say(ctx.state.get("pending")); ctx.state.set("pending", None)
```

### `@on_demand`
What **Run now** (dashboard, app) and `cli run <id>` run. Without one, Run now runs the first handler in the file.
```python
@on_demand
def now(ctx): ctx.toast("Manual run")
```

### What triggered the run: `ctx.event`
| trigger | `ctx.event` |
|---|---|
| `@on_time` | `{"type": "time", "at": "07:30"}` |
| `@on_motion` | `{"type": "motion", "level": 9.1, "seconds": 2.0}` (`seconds` = how long the motion had lasted, at least 1.5) |
| `@on_face` | `{"type": "face", "who": "Alex", "score": 0.81}` |
| `@on_presence` | `{"type": "presence", "who": "Alex", "change": "arrive"}` |
| `@on_near_home` | `{"type": "near_home", "who": "Alex", "km": 1.6}` |
| `@on_zone` | `{"type": "zone", "who": "Robin", "zone": "Robin's work", "change": "enter"}` |
| `@on_dashboard` | `{"type": "dashboard", "change": "connect"}` or `{"type": "dashboard", "change": "camera", "camera": {"on": False, "reason": "manual", "mode": "auto", "source": "hold"}}` |
| `@every` | `{"type": "every"}` |
| Run now / `@on_demand` | `{"type": "manual"}` |

---

## 5. API reference: ctx

`ctx` is the only argument of every handler. **Actions never crash your handler**: they return `True` when
done and `False` when skipped or failed, and every attempt (done, skipped and why, or error) is written to the run log.

### Speaking and showing

| call | what it does |
|---|---|
| `ctx.say(text, ignore_quiet_hours=False)` | Speaks on the dashboard with the Piper voice; the music gets quieter and Karu gets excited. Up to 600 characters. Skipped in quiet hours and when no dashboard is connected. |
| `ctx.toast(text)` | Shows a short message at the top of the dashboard for 5 s. Up to 200 characters. Not affected by quiet hours. |
| `ctx.dashboard.wake(ignore_quiet_hours=False)` | Wakes the dashboard screen. Skipped in quiet hours and when no dashboard is connected. |
| `ctx.dashboard.camera(on, until=None, reason="", force=False, next=None)` | Asks the dashboard camera to be on or off. `until="11:00"` (today, home time) or a datetime: when to stop; the dashboard also turns it off by itself then. `next` (with `on=False`): when it will be wanted again (`"07:30"` = the next 07:30, or a datetime), shown on the chip as "auto: idle, next 07:30". `reason`: a few words for the log (default: the automation's name). Only dashboards in camera mode **Auto** follow requests; **On** and **Off** ignore them. A new request ends a manual hold (a 🎥 tap in Auto); `force=True` says so explicitly and makes a failed camera retry at once. **Nothing beats mode Off.** Returns `False` if no dashboard is connected (taskd-api still remembers the request, so a dashboard that starts later picks it up). Camera requests don't count toward the hourly limit. |
| `ctx.dashboard.camera_state()` | What the dashboard last *reported* about its camera, e.g. `{"on": False, "mode": "auto", "reason": "manual", "hold": {"on": False, "remaining_s": 540}, "source": "hold", "age_s": 12.0}` (`{}` if it never reported). `mode`: `auto`, `on` or `off`. `reason`: `schedule` (following a request), `manual` (a 🎥 hold), `blocked` (the browser refuses the camera), `reload` (the page just loaded), `error` (no camera / it failed), `mode on`, `mode off`. `hold`: the 15-minute manual hold, or `None`. The dashboard reports on every change and every 30 s. |
| `ctx.dashboard.connected()` | `True` when a dashboard checked in during the last minute. |
| `ctx.dashboard.camera_wanted()` | What taskd-api is currently asking the camera to do, e.g. `{"on": True, "until": "…T11:00:00+04:00", "reason": "morning greeting"}`; `{"on": False}` after a taskd-api restart. Use it to re-send a lost camera request. |
| `ctx.dashboard.play_youtube(video_id=None, playlist_id=None)` | Plays a single YouTube video or a whole playlist on the dashboard (a `youtube-nocookie.com` iframe); give exactly one of the two. Skipped in quiet hours and when no dashboard is connected, like `say()`. |
| `ctx.dashboard.youtube_state()` | What the dashboard last *reported* about its YouTube player, e.g. `{"playing": True, "video_id": "…", "playlist_id": None, "title": "…", "age_s": 4.0}` (`{}` if it never reported). |

```python
ctx.say("Dinner is ready")
ctx.say("Fire alarm test", ignore_quiet_hours=True)
ctx.toast("Watching for the morning greeting")
ctx.dashboard.wake()
ctx.dashboard.camera(True, until="11:00")
ctx.dashboard.camera(False)
if not ctx.dashboard.connected(): ctx.log("dashboard is off")
ctx.dashboard.play_youtube(video_id="dQw4w9WgXcQ")
ctx.dashboard.play_youtube(playlist_id="PLxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")
```

### Music (Navidrome, played by the dashboard)

| call | what it does |
|---|---|
| `ctx.music.play(query="", ignore_quiet_hours=False)` | Plays a song, artist, album, playlist or genre; empty = shuffle everything. Skipped in quiet hours. |
| `ctx.music.play_choice(key=None)` | Plays the saved choice for `key` (an automation id; defaults to this automation's own id) — a YouTube video/playlist set from the **YouTube** tab/panel, or a Navidrome query. `False` if nothing is saved for it; the usual pattern is to fall back to your own `MUSIC_...` setting when it returns `False` (see `welcome_home.py` / `morning_greeting.py`). |
| `ctx.music.stop()` | Pauses the music — Navidrome and a playing YouTube video both. |
| `ctx.music.volume(level)` | Sets the Navidrome volume, 0-100. Not affected by quiet hours. |
| `ctx.music.is_playing()` | `True` if music is currently playing — Navidrome or YouTube (a read, like `ctx.dashboard.connected()`; `False` if it can't be checked). |

```python
ctx.music.play("Chill evening")      # a playlist name works too
ctx.music.play()                     # shuffle
ctx.music.stop()
ctx.music.volume(30)                 # gentle background level
if not ctx.music.is_playing(): ctx.music.play()
if not ctx.music.play_choice(): ctx.music.play("jazz")   # saved choice first, else a Navidrome fallback
```

### Phones

| call | what it does |
|---|---|
| `ctx.notify(who, text, tag=None)` | Sends a phone notification through Home Assistant to a person by name. Up to 500 characters. Not affected by quiet hours. `tag` (optional, up to 40 characters): a later notification with the same tag replaces the previous one on the phone instead of piling up -- give related notifications the same tag. |

```python
ctx.notify("Alex", "Robin just got home")
ctx.notify("Alex", "Robin just got home", tag="arrival:robin")   # a later one with this same tag replaces this one
```
Which phone a name goes to, in order: an explicit entry in `~/karu/data/notify_map.json` (gitignored; e.g.
`{"Alex": "notify.mobile_app_alex"}` -- a leading `notify.` is accepted and stripped, so you can paste it exactly
as Home Assistant's own UI shows a service), else their Home Assistant person entity's own device tracker, else
a loose name-match against the known notify services. The first is exact and never guesses; the other two are
heuristic (substring/prefix matching on names) and can occasionally pick the wrong person or find nobody if a
device tracker is named unexpectedly -- add an entry to `notify_map.json` to pin a name down for certain.
`cli services` prints what each name resolves to right now (today: `Alex` → `mobile_app_alex`, `Robin` →
`mobile_app_robin`).

### People (Home Assistant)

| call | what it does |
|---|---|
| `ctx.people.home()` | Names of the people at home now, e.g. `["Alex"]`. |
| `ctx.people.is_home(who)` | `True` if that person (first or full name) is home. |
| `ctx.people.all()` | Everyone: `[{"name": "Alex", "home": True, "km": 0.01, "state": "home"}]` (`km` = distance from home, or `None`). |

```python
home = ctx.people.home()
name = f", {home[0]}" if len(home) == 1 else ""
if ctx.people.is_home("Alex"): ctx.say("Hi Alex")
```

### Faces (local face recognition)

| call | what it does |
|---|---|
| `ctx.faces.recently_seen(name, minutes)` | `True` if the camera recognized this person (first or full name) in the last `minutes` -- a read, like `ctx.dashboard.connected()`; it never captures anything itself. See [section 13](#13-faces-local-face-recognition). |

```python
if ctx.faces.recently_seen("Alex", 5): ctx.log("Alex was just seen by the camera")
```

### Reminders (kombucha & co)

| call | what it does |
|---|---|
| `ctx.reminders.due()` | The batches that are ready today, e.g. `[{"key": "kombucha", "name": "kombucha", "started": "2026-10-31", "due_on": "2026-11-13", "due": True, "days": 13}]`. A read. |
| `ctx.reminders.all()` | Every reminder, due or not (`started` is `None` when no batch is going). |

The dates are set by voice/chat and the Telegram group ("I made kombucha", `/kombucha done`, `/kombucha stop`, `/kombucha`),
kept by taskd-api in `~/karu/data/reminders.json` (see `reminders.py`, where new kinds are added to `ITEMS`).
`reminders.py` in this folder does the reminding.

### Calendar

| call | what it does |
|---|---|
| `ctx.calendar.events(day=None, days=1)` | The household calendar's events from `day` (a date; default today) for `days` days, repeats expanded: `[{"id": 3, "title": "Dentist", "day": "2026-11-03", "time": "15:00", "repeat": "", "kind": "event"}]`. `time` is `None` for all-day events; `kind` is `"reminder"` for batch reminders (kombucha). A read. |

Events are added by voice ("add dentist on tuesday at 3pm to the calendar"), in Telegram (`/cal dentist tue 3pm`) or on the
dashboard's month view; see `agenda.py`. `calendar_reminders.py` in this folder sends the day's list and the hour-before reminders.

### Time

| call | what it does |
|---|---|
| `ctx.now()` | The current time as a datetime in **the home time zone**. |
| `ctx.quiet_hours()` | `True` between 22:00 and 07:00. |

```python
hhmm = ctx.now().strftime("%H:%M")     # "07:42"; compare as strings: "07:30" <= hhmm < "11:00"
weekday = ctx.now().weekday()          # 0 = Monday ... 6 = Sunday
```

### Weather

| call | what it does |
|---|---|
| `ctx.weather_summary()` | One sentence written by code from the dashboard's forecast, e.g. *"It's 14 degrees and partly cloudy outside. Today: up to 18, down to 9, 20% chance of rain."* |

```python
ctx.say("Good morning. " + ctx.weather_summary())
```

### Remembering things

| call | what it does |
|---|---|
| `ctx.state.get(key, default=None)` / `ctx.state[key]` | Reads a saved value (or `default`). |
| `ctx.state.set(key, value)` / `ctx.state[key] = value` | Saves a value: text, number, True/False, None, list or dict. Survives restarts. Each automation has its own state. |
| `ctx.state.delete(key)`, `key in ctx.state`, `ctx.state.all()` | Remove, check, or get everything as a dict. |
| `ctx.once_per_day(key="default")` | `True` the first time it is called today (home time) for that key, `False` after that. Survives restarts. It counts as "used" as soon as it returns True. |

```python
ctx.state["camera_on"] = True
if ctx.state.get("camera_on"): ...
if ctx.once_per_day("greeting"): ctx.say("Morning!")
```

### Notes for you and the status view

| call | what it does |
|---|---|
| `ctx.log(message)` | Adds a line to this run's log (`cli logs`, the dashboard's Recent runs). |
| `ctx.step(label)` | Shows what the automation is doing right now while it runs, e.g. "Waiting for the kettle". |
| `ctx.waiting(text)` | Marks the automation as **Waiting** in the status view with that sentence, e.g. `ctx.waiting("for motion until 11:00")`. `ctx.waiting(None)` clears it. Saved across restarts. |

### Other attributes
`ctx.id`, `ctx.name` (from META), `ctx.event` (above), `ctx.manual` (True for Run now / `cli run`),
`ctx.test` (True inside `cli test`: nothing real happens anyway, but you can log differently).

---

### The dashboard camera

The camera mode is chosen on the dashboard (⚙︎ → Camera: **Auto / On / Off**) or with the URL, `/dash?cam=auto`, `?cam=on`
or `?cam=off` (the old `?cam=managed` means auto). It is remembered by that browser.

| mode | what the camera does | the 🎥 chip says |
|---|---|---|
| **Auto** (default) | follows automations' `ctx.dashboard.camera(...)` requests, including `until`. The current request is applied on page load, on every reconnect and on every inbox poll, so a reloaded page resumes at once. | `auto: watching until 11:00`, `auto: idle, next 07:30` |
| **On** | always watching; requests are ignored | `on (manual)` |
| **Off** | hard off: nothing starts it, not even `force=True` requests; the server learns `mode off` | `off (manual)` |

- **A tap on 🎥 in Auto** starts a manual hold (camera on or off, the opposite of what auto wants). The hold ends after
  15 minutes, or as soon as the next automation camera request arrives, whichever is first. It is not kept across reloads.
  The chip shows `manual hold, auto resumes in 12 min`. In On/Off mode the chip flips between On and Off.
- **Blocked by the browser**: the chip turns red and says `blocked: allow the camera in the browser`; the page retries by itself every 30 s.
- **Out-of-date page**: the page tells the server its code version on every poll; when the code has changed, the chip says
  `reload needed · …` and a red "tap to reload" bar appears.
- The dashboard reports `camera_state` (on, mode, reason, hold) on every change and every 30 s; automations read it with
  `ctx.dashboard.camera_state()`, and the Automations panel shows it as a "Camera auto: on" pill.

## 6. Rules the engine always applies

- **Timezone**: everything is the home time zone (`zoneinfo`), never the server clock.
- **Quiet hours 22:00-07:00**: `say`, `dashboard.wake`, `music.play` and `dashboard.play_youtube` are skipped; pass `ignore_quiet_hours=True` to override for one call (`music.play` only).
  `toast`, `notify`, `camera`, `music.stop` and `music.volume` always work.
- **Dashboard connected**: `say`, `wake` and `play_youtube` are skipped if no dashboard checked in during the last minute.
- **20 runs per hour** for all automations together. A run counts once it does its first action; runs that only
  look and return don't count, and neither do camera requests (silent, and sometimes needed again and again).
  Past the limit, actions are skipped and logged as such.
- **30 seconds per run.** After that the run is marked as timed out, and any further `ctx` action in it is refused.
  Don't wait inside a handler; save state and let another trigger (`@every`, `@on_motion`) continue.
- **One run at a time per automation.** If a trigger comes while the previous run is still busy, it is skipped.
- **Errors are contained**: an exception fails only that run (shown in red with the line number); other automations keep going.
  A file that doesn't load (syntax error, bad decorator, missing META, a forbidden import) shows its error and doesn't run until fixed.
- **Restarts**: state, "already fired today", presence and pauses are saved, so a restart never fires something twice.
- **Pause all** (dashboard/app) stops all automatic runs. **Pause** on one card stops just that one. Run now still works while paused.

---

## 7. Add, change, disable, test, remove

| to… | do this |
|---|---|
| **add** | `cp automations/_template.py automations/my_thing.py`, set META `id` to `my_thing`, edit, save. Loaded within 2 s. |
| **change** | Edit and save. It reloads within 2 s; its state is kept. A run already in progress finishes with the old code. |
| **disable** | Set `"enabled": False` in META (it stays visible as *Off*), or tap **Pause** on its card (stays paused until **Resume**). |
| **test without side effects** | `cli test my_thing` (see below). Nothing is spoken, shown or switched; it prints what *would* happen. |
| **test with a fake clock** | Write a script like `automations/tests/test_morning_greeting.py`: `World("my_thing.py")` runs your file through a pretend day with the real engine, ctx and taskd-api code; only the dashboard page, Home Assistant, weather and music are pretend (see `automations/tests/fakes.py`: `w.dash.tap()`, `w.dash.load()`, `w.dash.blocked = True`, `w.dash.set_mode("off")`, `w.dash.label()`, `w.restart_api()`, `w.walk_past()`); the dashboard side is the real `camctl.js`, run in JavaScriptCore. Run: `~/karu/venv/bin/python -m automations.tests.test_morning_greeting`. `automations.tests.test_contract` checks that every `ctx` call in your files and this README really exists; `automations.tests.test_dashcam` covers the camera modes; `automations.tests.test_music` covers `MUSIC_AFTER_GREETING`; `automations.tests.test_welcome_home` covers `welcome_home.py` (arrivals, flapping, cooldowns, restarts). |
| **test for real** | `cli run my_thing`, or **Run now** on its card. |
| **remove** | Rename it to start with `_` (`_my_thing.py`) or move it to `~/archive`. |

After each change: `cli list` shows whether it loaded, `journalctl -u taskd-automations -n 20` shows the engine's view.

---

## 8. Command line

```
cli list                                  every automation: state, triggers, next run, last run, load errors
cli run <id>                              run it now for real (through the running engine) and print the result
cli test <id> [options]                   dry run, prints "WOULD say: …" etc.; nothing real happens, state isn't saved
     --at 08:00                           pretend it's this time today; @on_time handlers due by then run first, in order
     --date 2026-10-18                    pretend it's this day (to check weekdays/weekends)
     --simulate-motion                    then simulate one motion event
     --simulate-face NAME[:SCORE]         then simulate the camera recognizing NAME (default score 0.8)
     --simulate-zone NAME:enter|leave:ZONE   then simulate a Home Assistant zone change (e.g. "Robin:enter:Robin's work")
     --simulate-arrive NAME / --simulate-leave NAME / --simulate-near NAME[:KM]
     --home "Alex,Robin"                    pretend exactly these people are home ("" = nobody); default: the real people
     --offline                            pretend no dashboard is connected
cli logs [id] [-n 20]                     the run log, oldest first
cli services                              Home Assistant phone services, and which person goes to which
```

Example: `cli test morning_greeting --at 08:15 --simulate-motion --home "Alex"`

Without `--at` and simulations, `test` runs whatever is due right now, or the Run now handler.

---

## 9. Safety rules

Automations run unattended in your home, so they are kept to a small, predictable set of abilities.

1. **Everything outward goes through `ctx`.** Speaking, the camera, music, phones: only through the functions above.
2. **Only these imports**: `automations`, `datetime`, `time`, `random`, `math`, `re`, `json`, `zoneinfo`.
   No shell (`os`, `subprocess`), no network (`httpx`, `requests`, `urllib`, `socket`), no files.
3. **No `open()`, `eval()`, `exec()`, `getattr()`/`setattr()`, `__import__` and no `_underscore` attributes** (like `ctx._client`).
4. **Never put secrets in a file** (tokens, passwords), and don't try to read `~/karu/data` or `~/karu/health`.
5. **Don't wait inside handlers** (`time.sleep` of more than a second or two); the 30 s limit stops long runs.
6. **The engine never receives images.** The camera is only ever reported to automations as "motion, level 9.1"
   or, with face recognition enabled, "face: Alex, score 0.81" -- never a photo or a frame.

The engine checks rules 2 and 3 when it loads a file and refuses the file with a clear message (`Not allowed, line 3: import os …`).
This is a guard against mistakes, **not a sandbox**: a determined file could still misbehave, so only put files here that you have read.

---

## 10. Troubleshooting

| symptom | what to check |
|---|---|
| The card doesn't appear | `cli list`: is the file name lowercase, ending in `.py`, not starting with `_`? Does it show an ERROR line? |
| The card is red "Error" | The message names the line. Fix and save; it reloads by itself. Last-run errors clear after the next good run. |
| `AttributeError: 'Dashboard' object has no attribute …` (or another ctx function "missing") right after an update | The engine is running old code: hot reload covers automation files only, not `engine.py`, `ctx.py`, `__init__.py`. `cli services` and `cli list` say **RESTART NEEDED** when that happens, and the engine log says "engine code changed on disk". Fix: `sudo systemctl restart taskd-automations`. |
| "The automations engine isn't running" | `systemctl status taskd-automations` and `journalctl -u taskd-automations -n 50`. Restart: `sudo systemctl restart taskd-automations`. |
| Nothing is spoken | Quiet hours (22:00-07:00)? Dashboard open and Started? Sound not muted (🔊 chip)? `cli logs <id>` shows "skipped: …" with the reason. |
| Motion never triggers | The dashboard camera must be on. In camera mode Auto it is off unless an automation turned it on; the 🎥 chip says what it is doing ("auto: watching until 11:00", "auto: idle, next 07:30", "manual hold, auto resumes in 12 min"…) and, while on, shows the live motion level. Check the threshold in ⚙︎. |
| A time trigger didn't fire | Right days? (`cli test <id> --date …`). Engine down for more than 5 minutes at that moment? Paused? |
| Presence doesn't trigger | Home Assistant reachable? The status panel says "Home Assistant ok". The name must match a Home Assistant person (first or full name). |
| "limit of 20 runs per hour reached" | Something runs too often; usually a handler that acts on every motion. Add `once_per_day` or a state check. |
| "timed out after 30 s" | The handler waited too long. Split the work: save state, continue in `@every` or `@on_motion`. |
| `Not allowed, …` | See [Safety rules](#9-safety-rules). |

---

## 11. Worked examples

For a bigger real example, read `morning_greeting.py`: camera on at 07:30, greet the first person seen once a day,
retry when the dashboard is late, survive restarts, clean up at 11:00; it can also start music right after the
greeting (`MUSIC_AFTER_GREETING`, off by default). `welcome_home.py` (also in this folder, off by default) greets
whoever arrives home, by name, straight from `@on_presence("anyone", "arrive")` (no camera needed): it ignores GPS
flapping (`MIN_AWAY_MINUTES`), won't repeat too soon (`COOLDOWN_MINUTES`), and can start music and text whoever
isn't home yet (`NOTIFY_OTHERS`, off by default). `arrival_notify.py` (also in this folder) does the texting on
its own, independently of `welcome_home.py`: the moment anyone in `PEOPLE` arrives, everyone else gets notified
right away, with the same flapping/cooldown guards and a tag so a later notification replaces the last one
instead of piling up; `NOTIFY_ON_LEAVE` (off by default) does the same when someone leaves. `zone_events.py`
(also in this folder) goes further still, using `@on_zone` instead of `@on_presence`: it reacts to *any*
Home Assistant zone (e.g. a custom "Robin's work" zone), not just home, texting and speaking on the dashboard
both when someone enters a new zone and when they leave one (including leaving home) -- except arriving home
itself, which it deliberately leaves to `welcome_home.py`/`arrival_notify.py` so it isn't announced twice.

Each of these is a complete file. Copy it into `automations/<id>.py`, then `cli test <id> …` before relying on it.

### Example 1: Welcome home with music (`welcome_music.py`)
When Alex arrives, wait for the dashboard to see them, greet them and start a playlist, at most once a day.

```python
from automations import on_presence, on_motion

META = {"id": "welcome_music", "name": "Welcome home with music", "enabled": True,
        "description": "When Alex gets home: greet on the first motion and play music."}

WHO = "Alex"
PLAYLIST = ""          # a playlist, artist or genre name; "" = shuffle everything
WAIT_MINUTES = 15      # how long after arriving a motion still counts

@on_presence(WHO, "arrive")
def arrived(ctx):
    ctx.state["arrived_at"] = ctx.now().timestamp()
    ctx.waiting(f"for {WHO} to walk past the dashboard")
    ctx.log(f"{WHO} arrived")

@on_motion
def seen(ctx):
    t = ctx.state.get("arrived_at")
    if not t or ctx.now().timestamp() - t > WAIT_MINUTES * 60:
        return
    ctx.state["arrived_at"] = None
    ctx.waiting(None)
    if not ctx.once_per_day("welcome"):
        return
    ctx.dashboard.wake()
    ctx.say(f"Welcome home, {WHO}!")
    ctx.music.play(PLAYLIST)
```
Test: `cli test welcome_music --simulate-arrive Alex --simulate-motion --at 18:30`

### Example 2: Weather at 08:00 (`weather_eight.py`)
```python
from automations import on_time

META = {"id": "weather_eight", "name": "Weather at 8", "enabled": True,
        "description": "At 08:00, if someone is home, says the weather."}

@on_time("08:00", days="daily")
def weather(ctx):
    if not ctx.people.home():
        ctx.log("nobody home")
        return
    ctx.say("Good morning. " + ctx.weather_summary())
    ctx.toast(ctx.weather_summary())
```
Test: `cli test weather_eight --at 08:00` and `cli test weather_eight --at 08:00 --home ""`

### Example 3: Notify my phone when someone arrives (`arrival_phone.py`)
```python
from automations import on_presence

META = {"id": "arrival_phone", "name": "Arrival on my phone", "enabled": True,
        "description": "Sends Alex a notification when anyone else gets home."}

ME = "Alex"

@on_presence("anyone", "arrive")
def arrived(ctx):
    who = ctx.event["who"]
    if who.lower().startswith(ME.lower()):
        return                                   # not about myself
    ctx.notify(ME, f"{who} just got home ({ctx.now().strftime('%H:%M')})")
```
Test: `cli test arrival_phone --simulate-arrive Robin`

### Example 4: Evening dim reminder (`evening_dim.py`)
The assistant can't switch lights, so it reminds you, and repeats once if nobody was there to hear it.

```python
from automations import on_time, on_motion

META = {"id": "evening_dim", "name": "Evening dim reminder", "enabled": True,
        "description": "At 21:30 reminds whoever is home to dim the lights; repeats on the next motion if missed."}

AT = "21:30"
UNTIL = "22:00"                     # quiet hours start then anyway
TEXT = "It's getting late. Time to dim the lights."

@on_time(AT, days="daily")
def remind(ctx):
    if not ctx.people.home():
        return
    ctx.toast("💡 Dim the lights")
    if ctx.say(TEXT):
        ctx.state["done"] = ctx.now().date().isoformat()
    else:
        ctx.waiting(f"to remind on the next motion before {UNTIL}")

@on_motion
def remind_again(ctx):
    today = ctx.now().date().isoformat()
    if ctx.state.get("done") == today or not (AT <= ctx.now().strftime("%H:%M") < UNTIL):
        return
    if ctx.say(TEXT):
        ctx.state["done"] = today
        ctx.waiting(None)
```
Test: `cli test evening_dim --at 21:30` and `cli test evening_dim --at 21:45 --offline --simulate-motion`

---

## 12. YouTube: videos and playlists as the welcome-home/morning song

The **YouTube** tab in the app (search, Videos/Playlists toggle, paste a link) lets you search videos and
playlists, play one right now on the dashboard, and set one as the song `welcome_home.py` or `morning_greeting.py`
plays. No API key: video search reuses the navigator's own DuckDuckGo-based search; playlists (search, listing a
playlist's items, resolving a pasted playlist link) use `yt-dlp` for metadata only — it never downloads or saves
any media. A pasted single-video link resolves through YouTube's public oEmbed endpoint instead.

Playback happens on the dashboard: a `youtube-nocookie.com` iframe, controlled the same way as the navigator's
own video view (`postMessage`, no extra library). The dashboard also has its own compact "now playing" widget
next to the music one, with a bigger panel for play/pause/next/previous — search itself is phone/laptop-only.

### How to set the welcome-home (or morning) song
1. Open the **YouTube** tab in the app.
2. Search for a video or playlist (or paste a link), then tap **Set as welcome-home song** or **Set as morning
   song** on it. The header at the top of the tab shows the current choice for each.
3. Tap **▶ Preview** next to it to play it right now, for real, without waiting for an actual arrival or morning.
4. To go back to the plain Navidrome fallback (`MUSIC_ON_ARRIVAL` / `MUSIC_AFTER_GREETING` in the automation
   file), tap **Clear**.

Once a choice is saved, `welcome_home.py` / `morning_greeting.py` play it (via `ctx.music.play_choice()`)
instead of their own `MUSIC_ON_ARRIVAL` / `MUSIC_AFTER_GREETING` setting; `MUSIC_ONLY_IF_NOT_PLAYING` still
applies, and a YouTube video playing counts as "playing" the same way Navidrome does.

### Autoplay on the dashboard
Browsers block autoplay with sound unless the page has "engagement" with that site already, which an unattended
kiosk display never builds up on its own. If the dashboard shows "autoplay blocked, tap to play" instead of
starting a video by itself, launch its browser (Chrome or Edge, wherever that's started — a shortcut, a
scheduled task, a kiosk script) with `--autoplay-policy=no-user-gesture-required` added to its command line;
that one flag removes the restriction for everything the dashboard plays, YouTube included.

---

## 13. Faces: local face recognition

When the dashboard camera sees motion and face recognition is turned on, it captures one still frame from the
same camera stream it already uses for motion, checks it against the people you've enrolled, and -- once it's
confident -- tells the automations who it is. `welcome_home.py` uses that to greet the right person by name
instead of "whoever arrived" (see its `@on_face` handler), and `funny_greeting.py` (off by default) says a
rotating, personal, funny line for whoever it recognizes.

Everything runs locally: OpenCV's own **FaceDetectorYN** ("YuNet", finds faces in a frame) and
**FaceRecognizerSF** ("SFace", turns a face into a 128-number embedding), with the pre-trained ONNX models from
the [opencv_zoo](https://github.com/opencv/opencv_zoo) project, in `taskd/models/` (gitignored; not checked
into git because of their size -- see below for exactly which files). No image, video or face data ever leaves
this machine, and no cloud or paid service is involved anywhere in this feature.

**Privacy, specifically:**
- A camera frame is decoded, turned into an embedding, and discarded -- it is **never written to disk** by
  default. Enrollment photos stay wherever you put them (a folder you chose, or this browser's camera) --
  `faces.py` reads each one once, in memory, to compute its embedding, and keeps the number, never the photo.
  The one deliberate exception is the `debug_frames` setting below (off by default): while it's on, the last
  10 received frames are saved to `data/faces/debug/` for you to look at directly; turning it back off clears
  them immediately, and no HTTP route ever serves that folder.
- Two small files are kept in `~/karu/data/faces/` (gitignored, like the rest of `data/`): `people.json`
  (a name and a list of embeddings per enrolled person) and `settings.json` (on/off, the threshold, the
  `debug_frames` switch, and a running count of unrecognized faces seen -- see below).
- **Opt-in only**: only the people you enroll are ever recognized by name. Everyone else is `"unknown"`, and an
  unknown face is never stored or logged beyond that one counter -- no photo, no timestamp, no embedding.
- A global on/off switch exists in both the app (the **Faces** tab) and the CLI (`cli faces on` / `off`),
  **off by default**. A small 🙂 indicator appears on the dashboard's top bar whenever it's on.
- **Delete this person** (the Faces tab, or `cli faces delete <Name>`) removes everything stored for them --
  immediately and completely.

### How to turn it on
1. Install the two things it needs (one-time; `cli faces list` tells you if they're missing):
   - the venv: `opencv-python-headless` (`~/karu/venv/bin/pip install opencv-python-headless==4.14.0.94` or
     newer 4.x -- ask before changing this, same as any other package here)
   - the models, into `taskd/models/` (~37 MB total, fetched once, never updated automatically):
     `face_detection_yunet_2023mar.onnx` (YuNet, ~227 KB) and `face_recognition_sface_2021dec.onnx` (SFace,
     ~37 MB), both from `opencv/opencv_zoo` on GitHub. GitHub serves these through Git LFS, so fetch the real
     file (not the small LFS pointer text) from `media.githubusercontent.com/media/opencv/opencv_zoo/main/models/<folder>/<file>`,
     not `raw.githubusercontent.com`.
2. Enroll at least one person (below).
3. Turn it on: the **Faces** tab in the app (the switch at the top), or `cli faces on`.

### Enroll someone
- **From a folder of photos**: put 5+ ordinary photos of one person (clear, mostly-forward-facing, different
  angles/lighting help) in `data/faces/enroll/<Name>/` as `.jpg`/`.jpeg`/`.png`, then
  `cli faces enroll <Name>`. It reports how many faces it found in each photo and skips (doesn't error on) any
  photo with zero or several faces, and warns if fewer than 5 usable photos ended up enrolled.
- **From this browser's camera**: the **Faces** tab (app, not `/dash`) → "Enroll from this camera" → give a
  name → it takes 8 shots a little over a second apart, asking you to turn your head slightly between a few of
  them, then saves them all in one go. (This uses the browser you're using the app in, not the dashboard's own
  camera -- simpler, and you can enroll from your phone without walking to the dashboard.)
- **From Immich** (optional, if you run it): `cli faces import-immich <PersonName> [--limit 20]` finds that
  person in Immich's **People**, downloads up to `--limit` of their photos through Immich's own API, enrolls
  them, and keeps none of the downloaded images afterwards. Needs a read-only Immich API key saved (exactly,
  nothing else) in `~/karu/data/immich_key`: in Immich, Account Settings → API Keys → New API Key, grant it
  at least the People and Asset read permissions, and paste just the key into that file. Checked against
  Immich's own published API (people search, a person's statistics, a metadata search filtered by that
  person, asset thumbnails) -- if a future Immich version removes the (currently deprecated but still working)
  `personIds` filter this relies on, this command will need a small update.

### Tune the threshold
Matching uses cosine similarity between the new frame's embedding and the average of a person's enrolled ones;
a match counts once it's at or above the **threshold** (default 0.42 -- deliberately conservative: a wrong
guess is worse than an honest "unknown"). Use the **Faces** tab's **Test** box (a photo, or this browser's
camera) to see the actual score for a few real tries, and move the slider (or `cli faces threshold 0.42`) until
it reliably recognizes enrolled people without ever matching someone else. Higher = stricter.

### What the dashboard actually does
The camera stream itself asks for 1280x720 (`getUserMedia`, "ideal" so it degrades gracefully on a weaker
camera) -- 320x240 (the original setting) was too small to reliably find a face at normal walking distance.
On each accepted motion event (camera on, face recognition on) it captures a frame at the stream's own
resolution (capped at 960px on the longest side) from the same `getUserMedia` stream the camera chip already
uses (never a second stream), and POSTs it to `/faces/identify`. A person is only in frame for 1-3 seconds, so
it takes up to 5 frames about 500 ms apart (roughly 2 seconds total) and **stops at the first real match** --
not just the first frame that happens to contain a face, since one bad-angle/motion-blurred frame used to end
the whole attempt early even though the person was still right there. A recognition only "counts" -- and only
then is it told to the automations -- once it has seen **two matching frames of the same person** (the first
one that stopped the retry loop above, and the next walk-by's first match, if within 120 s -- it keeps a short
memory of the last name+count for this), **or one frame scoring above 0.65** (a very high-confidence single
match). It then sends `{type: "face", who, score}` to the server (`POST /dash/event`), which the engine turns
into `@on_face` for automations, same path as `motion`.

### If it doesn't seem to be working
`journalctl -u taskd-api -f | grep faces:` shows one line per `/faces/identify` call: the received image's
size, whether a face was found (its own detection score and size in pixels), the closest enrolled match and its
cosine score, the threshold, and the decision (`no_face`, `unknown`, `confirmed_after_N_frames`, or
`not_confirmed_only_N_match`). That tells you exactly where it's falling short -- no face found at all (camera
angle, distance, lighting), a face found but scoring below the threshold (wrong person, or re-enroll with more
photos), or found and matching but never confirmed (needs a second sighting within 120 s, or a higher-scoring
one). `cli faces list` shows who's enrolled and how many photos each has -- 5+ varied photos make a real
difference. Turn on `debug_frames` (`POST /faces/settings {"debug_frames": true}`; off by default) to save the
last 10 received frames to `data/faces/debug/` so you can look at exactly what the camera captured -- turn it
back off afterwards and the folder is cleared (never served over HTTP).

Detection itself (is there a face at all, before identity is even considered) uses a lower confidence than
OpenCV's own demo default (0.6, not 0.85) and upscales frames smaller than 480px on their short side (capped at
2.5x) -- both needed to reliably find a face at normal walking distance and camera resolution. Checked against
real non-face patterns (solid colour, noise, stripes, checkerboard, gradient): no false detections down to
0.5. The separate, stricter cosine **match** threshold above is what actually decides identity, so a spurious
detection (unlikely, but not impossible against real household clutter, which wasn't tested) would just score
"unknown", not a wrong name.

### Test it without walking anywhere
`cli test welcome_home --simulate-face Alex` / `cli test funny_greeting --simulate-face Alex:0.8` (see
[section 8](#8-command-line)) fire `@on_face` directly, no camera or dashboard needed.

---

## 14. Where things live

| what | where |
|---|---|
| your automations | `~/karu/taskd/automations/*.py` |
| the template | `automations/_template.py` |
| the first real automation | `automations/morning_greeting.py` (settings at the top), its tests in `automations/tests/` |
| engine, ctx, CLI | `automations/engine.py`, `automations/ctx.py`, `automations/cli.py`, decorators in `automations/__init__.py` |
| state and run log | `~/karu/data/automations_engine.sqlite3` |
| engine log | `journalctl -u taskd-automations` |
| service file | `deploy/taskd-automations.service` (installed in `/etc/systemd/system/`) |
| taskd-api side | `autobridge.py` (status, log, commands, people, notify), `inbox.py` (dashboard events) |
| Phone notify service mapping | `~/karu/data/notify_map.json` (gitignored, optional -- `{"Name": "notify.mobile_app_xxx"}`), read by `autobridge.phone_service()` |
| Arrival notifications | `automations/arrival_notify.py`; tests in `automations/tests/test_arrival_notify.py` |
| Zone events (any Home Assistant zone, not just home) | `automations/zone_events.py`; `@on_zone` in `automations/engine.py`/`__init__.py`; tests in `automations/tests/test_zone_events.py` (the automation) and `test_zone_trigger.py` (the engine support) |
| YouTube search/playlists/resolve, song choices | `ytbrowse.py`; `data/automation_media.json` (gitignored); app tab `youtube.js`, dashboard widget/panel in `dashx.js`; tests in `test_ytbrowse.py` |
| Face recognition | `faces.py`; ONNX models in `taskd/models/` (gitignored); `data/faces/people.json`, `data/faces/settings.json` (gitignored); folder-import photos in `data/faces/enroll/<Name>/` (yours, never written by code); app tab `faces.js`; dashboard capture code + 🙂 indicator in `dash.html`; tests in `test_faces.py`, `automations/tests/test_funny_greeting.py` |

HTTP endpoints (all need the `X-Token` header):

| endpoint | used by |
|---|---|
| `GET /automations/status`, `GET /automations/log?limit=20&id=…` | dashboard panel, app tab, voice "what automations are running?" |
| `POST /automations/pause-all`, `/resume-all`, `/{id}/pause`, `/{id}/resume`, `/{id}/run-now` | dashboard and app buttons, `cli run` |
| `POST /automations/report` | the engine, every 2 s (returns queued commands) |
| `GET /automations/people`, `POST /automations/notify`, `GET /automations/notify-services` | the engine |
| `POST /dash/push`, `GET /dash/state`, `GET /dash/events` | the engine to and from the dashboard |
| `GET /dash/inbox`, `POST /dash/event` | the dashboard |
| `GET /youtube/search?q=…&kind=video\|playlist`, `GET /youtube/playlist/{id}`, `GET /youtube/resolve?url=…` | the YouTube tab |
| `POST /faces/identify` (a JPEG body, rate-limited) | the dashboard's motion-triggered capture loop, and the Faces tab's Test box |
| `POST /faces/enroll` (`{name, images: [base64, ...]}`) | the Faces tab (camera or file upload), `cli faces enroll` |
| `GET /faces/people`, `DELETE /faces/people/{name}` | the Faces tab, `cli faces list` / `delete` |
| `GET /faces/settings`, `POST /faces/settings` (`{enabled, threshold}`) | the Faces tab, `cli faces on/off/threshold`, the dashboard's 🙂 indicator and capture loop |
| `GET /youtube/media`, `GET/POST/DELETE /youtube/media/{key}`, `POST /youtube/media/{key}/preview` | the YouTube tab (set/clear/preview a choice); the engine reads it through `ctx.music.play_choice()` |
