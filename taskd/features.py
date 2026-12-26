"""Everything Karu does, in one list, each thing with a switch (asked for by the owner): the "What Karu can
do" screen on the dashboard and in the app (guide.html) reads it, and a thing switched off isn't done -- asked for, he
says it's off and where to turn it back on; the things he does by himself just stop.

    GET  /features          {"groups": [{"name", "items": [{"id", "name", "what", "say": [examples], "on", "switch": bool}]}]}
    POST /features/{id}     {"on": true|false}

Kept in ~/karu/data/features.json ({"id": false} for what's off; everything is on unless it says otherwise).
The automations (welcome home, the morning greeting, ...) are listed too, with their own pause/resume as the switch.
"""
import os, json, threading
import config
from fastapi import APIRouter, HTTPException

FILE = config.data("features.json")
router = APIRouter()
_lock = threading.Lock()
PLACE = "“What Karu can do”"

# (id, name, what it is in a line, how it's asked / what it looks like, has a switch)
ASKED = [
    ("music", "Music", "Plays from the home library: an artist, a mood, a mix, the radio. At home or on the phone.",
     ["Play some jazz", "Turn on the music", "Next song", "I love this song", "Turn it down"], True),
    ("youtube", "YouTube", "Finds a video and plays it on the screen.", ["Play a video about dovetail joints on YouTube"], True),
    ("recipes", "Recipes", "Finds a well-rated recipe and shows it step by step.", ["I want to cook a crumble", "Next step", "Read the ingredients"], True),
    ("web", "Web search", "Searches the web and shows the results.", ["Search for tile adhesive drying time"], True),
    ("weather", "Weather", "The forecast, and the house's own weather station.", ["What's the weather?", "What's the temperature at home?"], True),
    ("where", "Where is everyone", "Who's home and where the others are.", [f"Where is {config.PARTNER}?", "Who's home?"], True),
    ("lists", "Lists", "The shopping list, the todo list and any other, shared with Telegram and the dashboard.",
     ["Add milk to the shopping list", "We bought the eggs", "What's on the shopping list?"], True),
    ("calendar", "Calendar", "Events with a day and a time; today's are sent in the morning.",
     ["Add dentist on Tuesday at 3pm to the calendar", "What's on tomorrow?"], True),
    ("reminders", "Reminders", "Reminds you at a time or on a day, on Telegram and out loud at home.",
     ["Remind me to call George at 5", "Remind me in 20 minutes to check the glue", "Remind me every Monday to water the plants"], True),
    ("memory", "Memory", "Keeps what you ask him to remember, and only that.",
     ["Remember that Nora's house is in Ashford", "What do you remember?", "Forget that..."], True),
    ("jobs", "Jobs: notes and hours", "Your sites: notes by voice, and the hours you spent there.",
     ["New job Nora's house", "I'm at Nora's", "Job note for Nora: the wall is damp", "My hours this week"], True),
    ("kombucha", "Kombucha", "Counts the days of a batch and reminds you when it's ready.", ["I made kombucha", "When is the kombucha ready?"], True),
    ("cloud", "Hard questions (cloud)", "A real question (a technique, a plan, an explanation) is answered by Claude on Anthropic's servers: "
     "the question and the last few lines of the talk are sent. Small talk and every command stay at home.",
     ["How do I fix a damp wall before tiling?", "What's the mix for a chalk paint?", "Ask Claude: ..."], True),
    ("chat", "Conversation", "Talking, stories, questions. A small local model: good company, not an expert.", ["Let's talk", "Tell me a story"], False),
    ("phone", "On the phone", "Alarms, timers, opening apps, texts and calls ready to send, the phone's own music.",
     ["Set an alarm for 7", "Open Maps", "Text Tom I'm late"], False),
]
ITSELF = [
    ("meals_ask", "What are we eating?", "Asks in Telegram every day, then the ingredients; what's missing goes on the shopping list.",
     ["/meal at 16:30 changes the time", "/meal lasagna"], True),
    ("site_hours", "Hours on site", "Counts your time at a job's place from where your phone is. Only visits are kept.", ["Say “I'm at Nora's” there once"], True),
    ("site_leave_note", "Note when leaving a site", "After half an hour or more on a site, your phone asks if there's anything to note.", [], True),
    ("debrief", "Evening debrief", "Home after a day on site: what you did, what's next, what to buy, in Telegram.", ["/debrief asks now"], True),
    ("week_hours", "The week's hours", "Sunday at 18:00 in Telegram: hours per job, with the days.", [], True),
]
NAMES = {f[0]: f[1] for f in ASKED + ITSELF}
SWITCHED = {f[0] for f in ASKED + ITSELF if f[4]}


def _load():
    try:
        with open(FILE, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def on(fid):
    """Is it switched on? (Anything unknown, or without a switch, is.)"""
    if fid == "music" and not config.MUSIC_DIR: return False   # Karu Music is a project of its own
    return fid not in SWITCHED or _load().get(fid) is not False


def set_on(fid, value):
    if fid not in SWITCHED: raise KeyError(fid)
    with _lock:
        d = _load(); d[fid] = bool(value)
        tmp = FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
        os.replace(tmp, FILE)


def off_say(fid):
    """What he says when asked for something switched off, or None when it's on."""
    if fid == "music" and not config.MUSIC_DIR: return "I can't play music: Karu Music isn't installed on this server."
    return None if on(fid) else f"{NAMES[fid]} is switched off. You can turn it back on in {PLACE}."


TOOLS = {"music_play": "music", "music_control": "music", "music_volume": "music", "youtube_play": "youtube", "set_greeting_song": "youtube",
         "web_search": "web", "recipe": "recipes", "weather": "weather", "where_is": "where", "calendar": "calendar",
         "list_add": "lists", "list_remove": "lists", "list_read": "lists", "list_create": "lists"}


def of_command(mc):
    """The feature a command (intent's dict) belongs to, or None."""
    if not isinstance(mc, dict): return None
    t = mc.get("target")
    if t == "jobs": return "jobs"
    if t == "memory": return "memory"
    if t == "reminder": return "kombucha"
    if t == "agenda": return "reminders" if mc.get("remind") else "calendar"
    if t == "ytbrowse": return "youtube"
    if t == "nav": return {"recipe": "recipes", "search_web": "web", "video": "youtube"}.get(mc.get("cmd"))
    if t == "lib" or (not t and mc.get("cmd")): return "music"
    return None


def gate(mc):
    """A command about to run -> the "it's switched off" sentence, or None to go ahead."""
    f = of_command(mc)
    return off_say(f) if f else None


def gate_tool(name):
    f = TOOLS.get(name)
    return off_say(f) if f else None


def _automations():
    try:
        import autobridge
        return [{"id": "auto:" + r["id"], "name": r.get("name") or r["id"], "what": r.get("description") or "", "say": [],
                 "on": bool(r.get("enabled", True)) and not r.get("paused"), "switch": True} for r in autobridge.status().get("rules", [])]
    except Exception:
        return []


def listing():
    def item(f):
        it = {"id": f[0], "name": f[1], "what": f[2], "say": f[3], "on": on(f[0]), "switch": f[4]}
        if f[0] == "cloud":   # which model answers, and whether it can at all
            import cloud
            c = cloud.get_cloud()
            it["choice"] = {"post": "/cloud", "field": "model", "value": c["model"], "options": [{"id": m["id"], "label": f"{m['name']}: {m['note']}"} for m in c["models"]]}
            it["note"] = ("Not working yet: " + c["why"] + ".") if not c["ready"] else f"This month: {c['month']['asks']} question{'s' if c['month']['asks'] != 1 else ''} sent."
        return it
    return {"groups": [{"name": "When you ask", "items": [item(f) for f in ASKED]},
                       {"name": "By himself", "items": [item(f) for f in ITSELF]},
                       {"name": "Automations at home", "items": _automations()}]}


@router.get("/features")
def get_features():
    return listing()


@router.post("/features/{fid}")
def post_feature(fid: str, body: dict):
    want = body.get("on")
    if not isinstance(want, bool): raise HTTPException(400, "on is true or false")
    if fid.startswith("auto:"):
        import autobridge
        (autobridge.resume_one if want else autobridge.pause_one)(fid[5:])
        return {"id": fid, "on": want}
    try: set_on(fid, want)
    except KeyError: raise HTTPException(404, "no such switch")
    return {"id": fid, "on": want}
