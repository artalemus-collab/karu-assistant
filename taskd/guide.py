"""Karu by buttons: instead of talking, tap. A list of what he can do; a tap leads to the next step, each time a few
choices and a field to say or write something else (asked for by the owner, to try beside the voice: nothing
to mishear). The screen is guide.html (the dashboard's menu and the app's Guide tab); this is what's behind it.

    POST /guide   {"step": "home", "args": {...}, "text": "typed or said"}
      -> {"title", "say", "buttons": [{"icon", "label", "step", "args"}], "input": {"hint", "step", "args"} | null}

No state is kept here: every button carries its own step and args, and an "input" says which step takes the text.
Text at a step with no input of its own is just said to Karu, as by voice (step "free"). Every step does the real
thing through the same code as the voice (lists.py, agenda.py, jobs.py, intent._run), and what's switched off in
features.py isn't offered.
"""
from fastapi import APIRouter, Header
import features

router = APIRouter()
STEPS = {}
HOME = {"icon": "🏠", "label": "Start", "step": "home", "args": {}}


def step(name, feature=None):
    def reg(fn):
        STEPS[name] = (fn, feature); return fn
    return reg


def B(icon, label, step_, **args):
    return {"icon": icon, "label": label, "step": step_, "args": args}


def out(title, say, buttons=(), ask=None):
    """ask: (hint, step, args) for the text field."""
    return {"title": title, "say": say, "buttons": list(buttons),
            "input": {"hint": ask[0], "step": ask[1], "args": ask[2] if len(ask) > 2 else {}} if ask else None}


def _intent():
    import intent
    return intent


def _run(mc, text=""):
    return _intent()._run(text, mc)[0] or "Done."


# ---------------- start ----------------
TOPICS = [("🎵", "Music", "music", "music"), ("🛒", "Lists", "lists", "lists"), ("📅", "Calendar", "calendar", "calendar"),
          ("🔔", "Remind me", "remind", "reminders"), ("🧰", "Jobs", "jobs", "jobs"), ("🍽", "Today's meal", "meal", "meals_ask"),
          ("🌦", "Weather", "weather", "weather"), ("📍", "Where is everyone", "where", "where"), ("🍳", "Recipe", "recipe", "recipes"),
          ("🧠", "Memory", "memory", "memory"), ("🍵", "Kombucha", "kombucha", "kombucha")]


@step("home")
def home(a, text):
    return out("Karu", "What do you need?", [B(i, l, s) for i, l, s, f in TOPICS if features.on(f)], ("Or say or write anything…", "free"))


@step("free")
def free(a, text):
    if not text: return home(a, text)
    say, _, _ = _intent().handle(text)
    return out("Karu", say or "Sorry, I couldn't think of an answer just now.", [], ("Anything else…", "free"))


# ---------------- music ----------------
@step("music", "music")
def music(a, text):
    try: top = [g for g in _intent().genres()[:8]]
    except Exception: top = []
    bs = [B("📻", "Radio Karu", "music.do", cmd="radio"), B("❤️", "Favourites", "music.do", cmd="favourites")]
    bs += [B("🎶", str(g).title(), "music.play", q=str(g)) for g in top]
    bs += [B("⏸", "Pause", "music.do", cmd="pause"), B("▶️", "Resume", "music.do", cmd="resume"), B("⏭", "Next", "music.do", cmd="next"),
           B("🔉", "Quieter", "music.do", cmd="volume", delta=-15), B("🔊", "Louder", "music.do", cmd="volume", delta=15), B("❓", "What's playing", "music.do", cmd="now")]
    return out("Music at home", "What would you like to hear?", bs, ("An artist, a song or a mood…", "music.play"))


@step("music.play", "music")
def music_play(a, text):
    q = (text or a.get("q") or "").strip()
    if not q: return music(a, "")
    r = music({}, "")
    r["say"] = _run({"cmd": "play", "query": q, "genre_first": _intent()._is_genre(q)}, "play " + q)
    return r


@step("music.do", "music")
def music_do(a, text):
    mc = {"cmd": a.get("cmd")}
    if a.get("delta"): mc["delta"] = a["delta"]
    r = music({}, "")
    r["say"] = _run(mc, str(a.get("cmd")))
    return r


# ---------------- lists ----------------
@step("lists", "lists")
def lists_(a, text):
    import lists
    name = lists.norm_list(a.get("list") or lists.DEFAULT)
    items = lists.items(name)
    others = [n for n in lists.all_lists() if n != name]
    say = (f"On the {name} list: " + lists.join([i["text"] for i in items]) + ". Tap one to tick it off.") if items else f"The {name} list is empty."
    bs = [B("✔️", i["text"], "lists.remove", list=name, item=i["text"]) for i in items[:30]] + [B("📝", n.capitalize() + " list", "lists", list=n) for n in others[:6]]
    return out(name.capitalize() + " list", say, bs, (f"Add to the {name} list (with commas)…", "lists.add", {"list": name}))


@step("lists.add", "lists")
def lists_add(a, text):
    import lists, telegram
    added = lists.add(a.get("list") or lists.DEFAULT, telegram.split_items(text or ""), "buttons") if text else []
    r = lists_(a, "")
    r["say"] = (f"Added {lists.join(added)}. " if added else "Nothing new to add. ") + r["say"]
    return r


@step("lists.remove", "lists")
def lists_remove(a, text):
    import lists
    done, _ = lists.remove(a.get("list") or lists.DEFAULT, [a.get("item") or ""])
    r = lists_(a, "")
    r["say"] = (f"Ticked off {lists.join(done)}. " if done else "") + r["say"]
    return r


# ---------------- calendar and reminders ----------------
@step("calendar", "calendar")
def calendar(a, text):
    import agenda
    span = a.get("span") or "today"
    say = agenda.run({"action": "read", "span": span})
    return out("Calendar", say, [B("📅", s.capitalize(), "calendar", span=s) for s in ("today", "tomorrow", "this week", "next week") if s != span],
               ("Add: what and when (dentist tuesday 3pm)…", "calendar.add"))


@step("calendar.add", "calendar")
def calendar_add(a, text):
    import agenda
    r = calendar({"span": "this week"}, "")
    if text: r["say"] = agenda.run({"action": "add", "text": text}, "buttons")
    return r


@step("remind", "reminders")
def remind(a, text):
    return out("Remind me", "What should I remind you of?", [], ("Call George, buy adhesive…", "remind.when"))


@step("remind.when", "reminders")
def remind_when(a, text):
    what = (text or a.get("what") or "").strip()
    if not what: return remind(a, "")
    import agenda
    wd = agenda.now().weekday()
    days = [agenda.WEEKDAYS[(wd + i) % 7].capitalize() for i in (2, 3)]
    opts = [("In an hour", "in 1 hour"), ("This evening at 6", "today at 18:00"), ("Tomorrow morning at 9", "tomorrow at 9:00"), ("Tomorrow", "tomorrow")] + [(d, "on " + d) for d in days] + [("In a week", "in 1 week")]
    if agenda.now().hour >= 18: opts.pop(1)
    return out("Remind me", f"“{what}”. When?", [B("⏰", l, "remind.set", what=what, when=w) for l, w in opts], ("Another time (friday at 3pm, in 20 minutes)…", "remind.set", {"what": what}))


@step("remind.set", "reminders")
def remind_set(a, text):
    import agenda
    what, when = (a.get("what") or "").strip(), (text or a.get("when") or "").strip()
    p = agenda.parse(f"remind me to {what} {when}")
    if not p or not p.get("remind"):
        r = remind_when({"what": what}, ""); r["say"] = f"I didn't understand “{when}” as a time. When should I remind you of “{what}”?"; return r
    return out("Remind me", agenda.run(p, "buttons"), [B("🔔", "Another reminder", "remind"), B("📅", "This week", "calendar", span="this week")])


# ---------------- jobs ----------------
@step("jobs", "jobs")
def jobs_(a, text):
    import jobs
    js = jobs.all_jobs()
    v = jobs.open_visit()
    at = next((j["name"] for j in js if v and j["id"] == v["job"]), None)
    say = (f"You're at {at} now. " if at else "") + ("Which job?" if js else "No jobs yet. Write a name to add your first one.")
    bs = [B("🧰", j["name"], "job", id=j["id"]) for j in js] + ([B("⏱", "My hours this week", "jobs.hours", span="this week"), B("⏱", "Last week", "jobs.hours", span="last week")] if js else [])
    return out("Jobs", say, bs, ("A new job's name…", "jobs.new"))


@step("jobs.new", "jobs")
def jobs_new(a, text):
    import jobs
    if not text: return jobs_(a, "")
    say = jobs.run({"op": "new", "job": text, "here": False}, "buttons")
    j = jobs.find(text)
    r = job({"id": j["id"]}, "") if j else jobs_(a, "")
    r["say"] = say
    return r


@step("jobs.hours", "jobs")
def jobs_hours(a, text):
    import jobs
    r = jobs_(a, ""); r["say"] = jobs.run({"op": "hours", "job": "", "span": a.get("span") or "this week"}); return r


def _job(a):
    import jobs
    return next((j for j in jobs.all_jobs() if j["id"] == a.get("id")), None)


@step("job", "jobs")
def job(a, text):
    import jobs
    j = _job(a)
    if not j: return jobs_(a, "")
    v = jobs.open_visit(); here = bool(v and v["job"] == j["id"])
    a0, b0, _ = jobs._span("this week")
    say = f"{j['name']}: {jobs.spoken(jobs.seconds(j, a0, b0))} this week." + (" You're there now." if here else "") + ("" if j["lat"] is not None else " I don't know where it is yet: tap “I'm here now” when you're there.")
    bs = [B("📖", "Read the notes", "job.do", id=j["id"], op="read"), B("⏱", "Hours this month", "job.do", id=j["id"], op="hours", span="this month"),
          B("📍", "I'm here now" if j["lat"] is None else "This is the place (move it here)", "job.do", id=j["id"], op="here"),
          B("⏹", "Stop the clock", "job.do", id=j["id"], op="stop") if here else B("▶️", "Start the clock", "job.do", id=j["id"], op="start"),
          B("✅", "The job is finished", "job.close", id=j["id"]), B("🧰", "Other jobs", "jobs")]
    return out(j["name"], say, bs, ("A note for this job…", "job.note", {"id": j["id"]}))


@step("job.note", "jobs")
def job_note(a, text):
    import jobs
    j = _job(a)
    if not j or not text: return job(a, "")
    say = jobs.run({"op": "note", "job": j["name"], "text": text}, "buttons")
    r = job(a, ""); r["say"] = say; return r


@step("job.do", "jobs")
def job_do(a, text):
    import jobs
    j = _job(a)
    if not j: return jobs_(a, "")
    op = a.get("op")
    say = jobs._here(j) if op == "here" else jobs.run({"op": op, "job": j["name"], "span": a.get("span") or ""}, "buttons")
    r = job(a, ""); r["say"] = say or r["say"]; return r


@step("job.close", "jobs")
def job_close(a, text):
    import jobs
    j = _job(a)
    if not j: return jobs_(a, "")
    if not a.get("sure"):
        return out(j["name"], f"Close {j['name']}? Its notes and hours are kept, but I stop counting time there.",
                   [B("✅", "Yes, it's finished", "job.close", id=j["id"], sure=True), B("↩️", "No, keep it", "job", id=j["id"])])
    say = jobs.run({"op": "close", "job": j["name"]})
    r = jobs_(a, ""); r["say"] = say; return r


# ---------------- the rest ----------------
@step("meal", "meals_ask")
def meal(a, text):
    import meals
    rec = meals._load()["days"].get(meals.today()) or {}
    if rec.get("dish"):
        need = rec.get("need") or []
        say = f"Today: {rec['dish']}." + (f" To buy: {', '.join(need)}." if need else "") + ("" if rec.get("stage") == "done" else " The rest is waiting in Telegram.")
    else: say = "Nothing decided for today yet. What are we eating?"
    return out("Today's meal", say, [B("🛒", "Shopping list", "lists")], ("Today's dish…", "meal.set"))


@step("meal.set", "meals_ask")
def meal_set(a, text):
    import meals
    if not text: return meal(a, "")
    try: meals.on_command("/meal " + text, "buttons"); say = f"{text.capitalize()} today. I've asked for the ingredients in Telegram: tap there what's missing and it goes on the shopping list."
    except RuntimeError: say = "I couldn't reach Telegram, so I didn't ask for the ingredients."
    return out("Today's meal", say, [B("🛒", "Shopping list", "lists")])


@step("weather", "weather")
def weather(a, text):
    it = _intent()
    say = it.weather_answer("what does the weather station say") if a.get("home") else it.weather_answer("")
    return out("Weather", say, [B("🏠", "At home (the station)", "weather", home=True), B("🌦", "Outside, today", "weather")])


@step("where", "where")
def where(a, text):
    it = _intent()
    import dashdata
    names = sorted(dashdata.people_locations())
    say = it.family_location_sentence(a.get("who")) if a.get("who") else it.family_location_sentence()
    return out("Where is everyone", say or "I can't see that right now.", [B("📍", n, "where", who=n) for n in names] + [B("👨‍👩‍👦", "Everyone", "where")])


@step("recipe", "recipes")
def recipe(a, text):
    if not text: return out("Recipe", "What do you want to cook? I'll put the best-rated recipe on the screen at home.", [], ("A dish…", "recipe"))
    say = _run({"target": "nav", "cmd": "recipe", "query": text}, "recipe " + text)
    return out("Recipe", say, [B("➡️", "Next step", "recipe.nav", cmd="next_step"), B("⬅️", "Previous step", "recipe.nav", cmd="prev_step"),
                               B("🧾", "Read the ingredients", "recipe.nav", cmd="read_ingredients"), B("✖️", "Close it", "recipe.nav", cmd="close")], ("Another dish…", "recipe"))


@step("recipe.nav", "recipes")
def recipe_nav(a, text):
    r = out("Recipe", "", [B("➡️", "Next step", "recipe.nav", cmd="next_step"), B("⬅️", "Previous step", "recipe.nav", cmd="prev_step"),
                                                         B("🧾", "Read the ingredients", "recipe.nav", cmd="read_ingredients"), B("✖️", "Close it", "recipe.nav", cmd="close")], ("Another dish…", "recipe"))
    r["say"] = _run({"target": "nav", "cmd": a.get("cmd")}, str(a.get("cmd")))
    return r


@step("memory", "memory")
def memory(a, text):
    import brain
    ms = brain.mems()
    say = ("You asked me to remember: " + "; ".join(m.rstrip(".") for m in ms[:10]) + ". Tap one to forget it.") if ms else "Nothing yet. Write something for me to remember."
    return out("Memory", say, [B("🗑", m[:40], "memory.forget", text=m) for m in ms[:12]], ("Remember that…", "memory.add"))


@step("memory.add", "memory")
def memory_add(a, text):
    import brain
    say = brain.memory_run({"op": "add", "text": text}) if text else ""
    r = memory(a, ""); r["say"] = say or r["say"]; return r


@step("memory.forget", "memory")
def memory_forget(a, text):
    import brain
    say = brain.memory_run({"op": "forget", "text": a.get("text") or ""})
    r = memory(a, ""); r["say"] = say; return r


@step("kombucha", "kombucha")
def kombucha(a, text):
    import reminders
    say = reminders.run(a["do"], "kombucha", "buttons") if a.get("do") in ("made", "stop") else reminders.describe(reminders.status("kombucha"))
    return out("Kombucha", say, [B("🍵", "I made a batch today", "kombucha", do="made"), B("⏹", "No batch going", "kombucha", do="stop")])


def run(step_, args=None, text=""):
    fn, feature = STEPS.get(step_) or STEPS["home"]
    text = (text or "").strip()[:500]
    if feature and (off := features.off_say(feature)):
        r = home({}, ""); r["say"] = off; return r
    try: r = fn(dict(args or {}), text)
    except Exception as e:
        r = home({}, ""); r["say"] = f"Sorry, that didn't work ({type(e).__name__})."
    if step_ != "home" and not any(b["step"] == "home" for b in r["buttons"]): r["buttons"].append(HOME)
    if not r["input"]: r["input"] = {"hint": "Or say or write anything…", "step": "free", "args": {}}
    return r


@router.post("/guide")
def post_guide(body: dict, x_token: str = Header(""), authorization: str = Header("")):
    import users
    users.SPEAKER.set(users.who(x_token, authorization) or "home")   # whose memories the Memory step shows and adds to
    a = body.get("args")
    return run(str(body.get("step") or "home"), a if isinstance(a, dict) else {}, str(body.get("text") or ""))
