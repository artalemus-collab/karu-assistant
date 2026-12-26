"""Tests for meals.py: the day's meal asked in the Telegram group, the ingredients, and what's missing put on the
shopping list. Telegram, the clock and the recipe finder are faked; a temporary folder, nothing real is touched.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_meals.py
"""
import os, sys, tempfile, time
from datetime import datetime
import lists, meals, telegram

failed = 0
def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))
def scenario(title): print(f"\n--- {title}")

tmp = tempfile.mkdtemp()
meals.FILE = os.path.join(tmp, "meals.json"); lists.DB = os.path.join(tmp, "lists.sqlite3")
CLOCK = [datetime(2026, 11, 12, 10, 0, tzinfo=meals.TZ)]
meals.now = lambda: CLOCK[0]
def at(hhmm, day=12): CLOCK[0] = datetime(2026, 11, day, int(hhmm[:2]), int(hhmm[3:]), tzinfo=meals.TZ)

sent, edits = [], []
def fake_send(text, chat_id=None, buttons=None):
    sent.append({"text": text, "buttons": buttons, "message_id": len(sent) + 100}); return sent[-1]
def fake_call(method, **kw):
    edits.append((method, kw)); return {}
telegram.send, telegram._call, telegram.settings, telegram.ready = fake_send, fake_call, lambda: {"chat_id": 1}, lambda: True
def labels(m): return [b["text"] for row in m["buttons"] or [] for b in row]
def data(m, label): return next(b["callback_data"] for row in m["buttons"] for b in row if b["text"].endswith(label))
def shopping(): return [i["text"] for i in lists.items("shopping")]
def group(text, by="Alex", reply_to=None):
    """A message in the group, as telegram._on_update handles it -> the bot's plain reply, if any."""
    r = meals.on_command(text, by)
    if r is not None: return r
    if meals.is_mine(reply_to) and meals.on_text(text, by, replied=True): return ""
    r = telegram.handle_text(text, by, 1)
    if r is None and meals.on_text(text, by): return ""
    return r

scenario("the daily question")
check("not before 11:00", not meals.due())
at("11:00"); check("due at 11:00", meals.due())
meals.ask()
check("asked in the group", "What are we eating today?" in sent[-1]["text"] and labels(sent[-1]) == ["Not today"], sent[-1])
check("once a day", not meals.due())
at("11:05", day=13); check("again the next day", meals.due()); at("11:05")
at("21:00", day=13); check("not late in the evening", not meals.due()); at("11:05")

scenario("the dish, the ingredients, what's missing")
check("family talk isn't a dish", group("did you see what the neighbour did to his fence this morning, unbelievable") is None and len(sent) == 1)
check("a list command still works", group("add bread") == "Added bread to shopping." and len(sent) == 1, sent)
group("we're having lasagna")
check("the dish is taken, the ingredients asked", sent[-1]["text"].startswith("Lasagna today. What goes in it?") and labels(sent[-1]) == ["📖 Find a recipe", "✅ We have everything"], sent[-1])
group("pasta sheets, mince, tomato sauce, cheese and milk")
m = sent[-1]
check("a button per ingredient", m["text"] == "For the lasagna, tap what we need to buy:" and labels(m) == ["pasta sheets", "mince", "tomato sauce", "cheese", "milk", "✅ Done"], m)
meals.on_button(data(m, "mince"), "Alex", m["message_id"]); meals.on_button(data(m, "cheese"), "Robin", m["message_id"])
check("tapped ones are on the shopping list", shopping() == ["bread", "mince", "cheese"], shopping())
kb = [b["text"] for row in edits[-1][1]["reply_markup"]["inline_keyboard"] for b in row]
check("and marked on their buttons", kb == ["pasta sheets", "🛒 mince", "tomato sauce", "🛒 cheese", "milk", "✅ Done"], kb)
meals.on_button(data(m, "cheese"), "Alex", m["message_id"])
check("a second tap takes it off again", shopping() == ["bread", "mince"], shopping())
meals.on_button(data(m, "Done"), "Alex", m["message_id"])
check("the summary", sent[-1]["text"] == "🛒 On the shopping list for the lasagna: mince.", sent[-1])
n = len(sent)
check("the day is closed: later talk is left alone", group("pizza") is None and len(sent) == n)
check("/meal says where it stands", group("/meal").startswith("Today: lasagna. To buy: mince."), group("/meal"))

scenario("we have everything; not today; a reply to the question")
at("11:00", day=13); meals.ask(); group("soup")
meals.on_button(data(sent[-1], "We have everything"), "Alex", sent[-1]["message_id"])
check("nothing to buy", sent[-1]["text"] == "We have everything for the soup. Enjoy!" and shopping() == ["bread", "mince"], sent[-1])
at("11:00", day=14); meals.ask()
meals.on_button(data(sent[-1], "Not today"), "Alex", sent[-1]["message_id"])
check("not today", sent[-1]["text"] == "OK, no meal plan today." and not meals.due(), sent[-1])
at("11:00", day=15); meals.ask(); q = sent[-1]["message_id"]
group("the big chicken thing with rice and vegetables that Robin's mother makes on Sundays", reply_to=q)
check("a long answer counts when it's a reply to the question", sent[-1]["text"].startswith("The big chicken thing"), sent[-1])
group("nothing")
check("'nothing' closes it", sent[-1]["text"].startswith("We have everything for the big chicken thing"), sent[-1])

scenario("ingredients from a recipe")
import nav
nav.find_recipe = lambda q, site=None: ("recipe", {"url": "https://www.marmiton.org/x", "ingredients": [
    "2 cups all-purpose flour, sifted", "500 g de boeuf haché", "3 cloves garlic (crushed)", "1 pinch of salt", "2 eggs", "200 ml milk or cream", "2 eggs"]}, "")
at("11:00", day=16); meals.ask(); group("/meal crumble")   # (/meal <dish> also works without waiting for the question)
m = sent[-1]; meals.on_button(data(m, "Find a recipe"), "Alex", m["message_id"])
for _ in range(50):
    if sent[-1]["text"].startswith("For the crumble"): break
    time.sleep(0.1)
check("amounts dropped, no doubles", labels(sent[-1]) == ["all-purpose flour", "boeuf haché", "garlic", "salt", "eggs", "milk", "✅ Done"], sent[-1])
check("says where they're from", "(ingredients from " in sent[-1]["text"], sent[-1]["text"])

scenario("/meal settings")
check("/meal at 16:30", group("/meal at 16:30") == "I'll ask what we're eating every day at 16:30.")
at("12:00", day=17); check("not due at noon any more", not meals.due())
at("16:30", day=17); check("due at 16:30", meals.due())
group("/meal off"); check("/meal off", not meals.due())
group("/meal on"); check("/meal on", meals.due())

print("\nALL PASS" if not failed else f"\nFAILED: {failed}")
sys.exit(1 if failed else 0)
