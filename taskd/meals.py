"""Today's meal, asked in the Telegram group every day: what are we eating, what goes in it, and what of that is
missing -- which goes on the shopping list (lists.py). 

    Karu  🍽 What are we eating today?                               [Not today]
    Alex   lasagna
    Karu  Lasagna today. What goes in it? Send the ingredients...     [📖 Find a recipe] [✅ We have everything]
    Alex   pasta sheets, mince, tomato sauce, cheese, milk
    Karu  For the lasagna, tap what we need to buy:                   [pasta sheets] [mince] [tomato sauce] ... [✅ Done]
          (a tap puts it on the shopping list and marks it 🛒; a second tap takes it off again)
    Karu  🛒 On the shopping list for the lasagna: mince, cheese.

An answer is a message the bot's other commands didn't take (telegram.handle_text), while a question is open: the dish
until the day ends (a short message, or a reply to the question), the ingredients for two hours after. "Find a recipe"
takes the ingredients from the best-rated recipe (nav.find_recipe: a real page, never made up), amounts dropped.

    /meal            where today's meal stands, or asks now          /meal lasagna     today's dish, said outright
    /meal at 16:30   the time of the daily question (default 11:00)  /meal off · /meal on

Stored in ~/karu/data/meals.json: {"on", "ask_at", "days": {"2026-11-11": {"stage", "dish", "ingredients", "need", ...}}}.
"""
import os, re, json, time, threading, logging
import config
from datetime import datetime
from zoneinfo import ZoneInfo
import lists

FILE = config.data("meals.json")
TZ = config.TZ
ASK_AT = "11:00"          # the daily question, the home time zone (changed in the group with /meal at 16:30)
ASK_UNTIL = "20:30"       # not asked later than this (the server was down at ASK_AT: asked when it's back, until then)
INGREDIENTS_WAIT_S = 7200
MAX_INGREDIENTS = 24
log = logging.getLogger("meals")
_lock = threading.RLock()


def now():
    return datetime.now(TZ)


def _tg():
    import telegram
    return telegram


def _load():
    try:
        with open(FILE, encoding="utf-8") as f: d = json.load(f)
    except (OSError, ValueError): d = {}
    if not isinstance(d, dict): d = {}
    d.setdefault("on", True); d.setdefault("ask_at", ASK_AT); d.setdefault("days", {})
    return d


def _save(d):
    for k in sorted(d["days"])[:-400]: d["days"].pop(k)   # a bit over a year is kept
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, FILE)


def today():
    return now().date().isoformat()


def _the(dish):
    return dish if re.match(r"^(?:the|a|an|some|le|la|les|l')\b", dish, re.I) else "the " + dish


# ---------------- the three questions ----------------
def ask(by="Karu"):
    """The day's question, in the group -> True if it went out."""
    with _lock:
        d = _load()
        m = _tg().send("🍽 What are we eating today?\nAnswer here and I'll ask what goes in it, then put what's missing on the shopping list.",
                       buttons=[[{"text": "Not today", "callback_data": f"ml:{today()}:skip"}]])
        d["days"][today()] = {"stage": "asked", "asked": time.time(), "msg": m.get("message_id")}
        _save(d)
    return True


def _set_dish(d, rec, dish, by):
    dish = re.sub(r"\s+", " ", dish).strip(" .!,")[:60]
    dish = re.sub(r"^(?:we(?:'re| are)? (?:eating|having|making|cooking|going to (?:eat|have|make|cook))|(?:i'?m|i am|i'?ll|i will|we'?ll|we will) (?:making|cooking|having|eating|make|cook|have|eat)|"
                  r"(?:it'?s|it is|it will be|maybe|probably|let'?s (?:have|make|do|eat)|tonight|today)[,:]?)\s+", "", dish, flags=re.I).strip(" .!,") or dish
    rec.update(stage="dish", dish=dish, by=by, at=time.time(), ingredients=[], need=[])
    m = _tg().send(f"{dish[:1].upper() + dish[1:]} today. What goes in it? Send the ingredients (with commas), and then you tap the ones we need to buy.",
                   buttons=[[{"text": "📖 Find a recipe", "callback_data": f"ml:{today()}:recipe"}],
                            [{"text": "✅ We have everything", "callback_data": f"ml:{today()}:have"}]])
    rec["msg"] = m.get("message_id")
    _save(d)


def _keyboard(day, rec):
    need = {n.lower() for n in rec.get("need") or []}
    btns = [{"text": (("🛒 " if x.lower() in need else "") + x)[:40], "callback_data": f"ml:{day}:n:{i}"} for i, x in enumerate(rec["ingredients"])]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    return rows + [[{"text": "✅ Done", "callback_data": f"ml:{day}:done"}]]


def _offer(d, day, rec, items, source=""):
    seen, ing = set(), []
    for x in items:
        x = re.sub(r"\s+", " ", str(x)).strip(" .;:-")[:40]
        if x and x.lower() not in seen: seen.add(x.lower()); ing.append(x)
    ing = ing[:MAX_INGREDIENTS]
    if not ing: return False
    rec.update(stage="ingredients", ingredients=ing, need=[])
    m = _tg().send(f"For {_the(rec['dish'])}, tap what we need to buy" + (f" (ingredients from {source})" if source else "") + ":",
                   buttons=_keyboard(day, rec))
    rec["msg"] = m.get("message_id")
    _save(d)
    return True


def _finish(d, rec, nothing=False):
    need = rec.get("need") or []
    rec["stage"] = "done"
    _save(d)
    if need: return f"🛒 On the shopping list for {_the(rec['dish'])}: {lists.join(need)}."
    return f"We have everything for {_the(rec['dish'])}. Enjoy!" if rec.get("dish") else "OK, no meal plan today."


NOTHING_RE = re.compile(r"^(?:nothing|none|we have (?:everything|it all|all of it)|all good|got everything|everything'?s? (?:here|there|at home))\W*$", re.I)
_QTY = re.compile(r"^(?:about |approx\.? |environ )?[\d\s/.,½¼¾⅓⅔⅛x×-]*(?:(?:kg|g|gr|mg|ml|cl|dl|l|tsp|tbsp|teaspoons?|tablespoons?|cups?|oz|ounces?|lbs?|pounds?|cloves?|"
                  r"pinch(?:es)?|cans?|tins?|jars?|slices?|sticks?|bunch(?:es)?|sprigs?|handfuls?|packs?|packets?|pieces?|sheets?|large|medium|small|"
                  r"c\.? ?à ?[sc]\.?|cuill[eè]res?(?: à (?:soupe|caf[eé]))?|sachets?|gousses?|tranches?|pinc[ée]es?|bo[iî]tes?|verres?|brins?|feuilles?|litres?|grammes?)\b\.?\s*)*"
                  r"(?:of |de |d'|du |des )?", re.I)


def plain_ingredient(s):
    """'2 cups all-purpose flour, sifted' -> 'all-purpose flour': what you'd write on a shopping list."""
    s = re.sub(r"\([^)]*\)", " ", str(s))
    s = _QTY.sub("", s.strip(), count=1)
    s = re.split(r",|;| - | – |\bor\b|\bou\b", s)[0]
    return re.sub(r"\s+", " ", s).strip(" .:-").lower()


def _from_recipe(day):
    """The "Find a recipe" button: the best-rated recipe's ingredients (a few seconds on the web), then the buttons."""
    import nav
    with _lock:
        rec = _load()["days"].get(day) or {}
    dish = rec.get("dish") or ""
    try:
        mode, payload, _ = nav.find_recipe(dish)
        ing = [plain_ingredient(i) for i in (payload or {}).get("ingredients") or []] if mode == "recipe" else []
        src = nav.site_name(nav._domain(payload["url"])) if ing and (payload or {}).get("url") else ""
    except Exception as e:
        log.warning("meals: recipe lookup failed: %s", type(e).__name__); ing, src = [], ""
    with _lock:
        d = _load(); rec = d["days"].get(day)
        if not rec or rec.get("stage") != "dish": return
        try:
            if not (ing and _offer(d, day, rec, ing, src)):
                _tg().send(f"I couldn't find a recipe for {dish}. Send me the ingredients and I'll do the rest.")
        except RuntimeError: pass


# ---------------- from the group ----------------
MEAL_CMD = re.compile(r"^/(?:meal|dinner|eat)(?:@\w+)?(?:\s+(.+))?$", re.I | re.S)


def is_mine(message_id):
    """Is this (replied-to) message today's open question?"""
    rec = _load()["days"].get(today()) or {}
    return bool(message_id) and rec.get("msg") == message_id and rec.get("stage") in ("asked", "dish")


def on_command(text, by=""):
    """/meal ... -> a reply (or "" when it sent its own messages), or None if it isn't a /meal command."""
    m = MEAL_CMD.match(text.strip())
    if not m: return None
    arg = (m.group(1) or "").strip()
    with _lock:
        d = _load(); day = today(); rec = d["days"].get(day)
        if arg.lower() in ("off", "stop"):
            d["on"] = False; _save(d); return "OK, I won't ask about meals. /meal on brings it back; /meal still asks once."
        if arg.lower() in ("on", "start"):
            d["on"] = True; _save(d); return f"I'll ask what we're eating every day at {d['ask_at']}."
        t = re.fullmatch(r"(?:at\s+)?(\d{1,2})[:h.](\d{2})", arg, re.I)
        if t and int(t[1]) < 24 and int(t[2]) < 60:
            d["ask_at"] = f"{int(t[1]):02d}:{t[2]}"; d["on"] = True; _save(d)
            return f"I'll ask what we're eating every day at {d['ask_at']}."
        if arg:
            rec = d["days"].setdefault(day, {})
            _set_dish(d, rec, arg, by); return ""
        if rec and rec.get("stage") == "done" and rec.get("dish"):
            need = rec.get("need") or []
            return f"Today: {rec['dish']}." + (f" To buy: {lists.join(need)}." if need else " We have everything.") + " (/meal pizza changes it)"
        if rec and rec.get("stage") == "dish": return f"Today: {rec['dish']}. Send me the ingredients, with commas."
        if rec and rec.get("stage") == "ingredients": return f"Today: {rec['dish']}. Tap what we need to buy in my message above, then Done."
    ask(by); return ""


def on_text(text, by="", replied=False):
    """A message nothing else took (or a reply to the open question) -> True if it answered today's question."""
    t = re.sub(r"[ \t]+", " ", (text or "").strip())
    if not t or t.startswith("/"): return False
    with _lock:
        d = _load(); day = today(); rec = d["days"].get(day)
        if not rec: return False
        if rec.get("stage") == "asked":
            if not replied and (len(t.split()) > 8 or "?" in t or "\n" in t): return False   # the family talking, not a dish
            _set_dish(d, rec, t, by); return True
        if rec.get("stage") == "dish":
            if NOTHING_RE.match(t):
                _tg().send(_finish(d, rec)); return True
            items = _tg().split_items(t)
            if not replied:
                if time.time() - rec.get("at", 0) > INGREDIENTS_WAIT_S or "?" in t: return False
                if len(items) == 1 and len(t.split()) > 4: return False
            return _offer(d, day, rec, items)
    return False


def on_button(data, by="", message_id=None):
    """A tap on one of the buttons ("ml:<day>:<what>[:<n>]")."""
    parts = data.split(":")
    if len(parts) < 3: return
    day, what, tg = parts[1], parts[2], _tg()
    def strip_buttons():
        try: tg._call("editMessageReplyMarkup", chat_id=tg.settings().get("chat_id"), message_id=message_id, reply_markup={"inline_keyboard": []})
        except RuntimeError: pass
    with _lock:
        d = _load(); rec = d["days"].get(day)
        if not rec or rec.get("stage") == "done" or rec.get("msg") != message_id:
            strip_buttons(); return   # an old question
        if what == "skip":
            strip_buttons(); rec["stage"] = "done"; _save(d); tg.send("OK, no meal plan today."); return
        if what == "have" and rec.get("stage") == "dish":
            strip_buttons(); tg.send(_finish(d, rec)); return
        if what == "recipe" and rec.get("stage") == "dish":
            strip_buttons(); tg.send(f"Looking for a {rec['dish']} recipe…")
            threading.Thread(target=_from_recipe, args=(day,), daemon=True).start(); return
        if what == "n" and rec.get("stage") == "ingredients" and len(parts) == 4 and parts[3].isdigit() and int(parts[3]) < len(rec["ingredients"]):
            x = rec["ingredients"][int(parts[3])]
            if x.lower() in [n.lower() for n in rec["need"]]:
                rec["need"] = [n for n in rec["need"] if n.lower() != x.lower()]; lists.remove(lists.DEFAULT, [x])
            else:
                rec["need"].append(x); lists.add(lists.DEFAULT, [x], by)
            _save(d)
            try: tg._call("editMessageReplyMarkup", chat_id=tg.settings().get("chat_id"), message_id=message_id, reply_markup={"inline_keyboard": _keyboard(day, rec)})
            except RuntimeError: pass
            return
        if what == "done" and rec.get("stage") == "ingredients":
            strip_buttons(); tg.send(_finish(d, rec)); return


# ---------------- every day ----------------
def due(d=None):
    d = d or _load(); hhmm = now().strftime("%H:%M")
    import features
    return features.on("meals_ask") and bool(d["on"]) and d["ask_at"] <= hhmm < max(ASK_UNTIL, d["ask_at"]) and today() not in d["days"]


def _loop():
    while True:
        time.sleep(30)
        try:
            if _tg().ready() and due(): ask()
        except Exception as e:
            log.warning("meals: the daily question failed: %s", type(e).__name__)


_started = False
def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, daemon=True, name="meals").start()
